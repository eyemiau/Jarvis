from jarvis.core.privacy import PrivacyController
from jarvis.storage.runtime_state import Checkpoint
from jarvis.storage.writer import CommitOutcomeUnknown, DatabaseWriter, StorageError
from jarvis.tracking.capture import (
    SECOND,
    BoundarySource,
    Capture,
    CaptureSequence,
    Clock,
    PollSchedule,
)
from jarvis.tracking.collector import ActivityCollector
from jarvis.tracking.intervals import Interval, IntervalProcessor
from jarvis.tracking.privacy import Adapter, Observation


class IntervalSession:
    """Core owns commands, delivery and commits. Capture can precede delivery."""

    def __init__(self, writer: DatabaseWriter, clock: Clock, adapter: Adapter):
        self.writer = writer
        self.clock = clock
        self._privacy = PrivacyController(writer)
        self.gate = self._privacy.gate
        run = writer.begin_run()
        previous = run.previous.checkpoint if run.previous else None
        self.processor = IntervalProcessor(
            run.run_id, previous.observed_at if previous else None
        )
        self.captures = CaptureSequence(run.run_id, clock)
        self.collector = ActivityCollector(self.gate, adapter, self.captures)
        now, _ = clock.now()
        self.schedule = PollSchedule(now)
        self._last_save = now
        self._generation = self.gate.begin()
        self._blocked: set[str] = set()
        self._closed = False
        self._storage_failed = False

    def command(self, name: str, value: str = "") -> None:
        self._privacy.command(name, value)
        generation = self.gate.begin()
        if generation != self._generation:
            # The privacy barrier also invalidates uncommitted detailed data in Core.
            self.processor.discard_pending()
            self._generation = generation
        if self._privacy.failed:
            raise StorageError(self._privacy.notice)

    def lifecycle(self, event: str, capture: Capture | None = None) -> None:
        if event not in {"lock", "sleep", "unlock", "resume"}:
            raise ValueError("Unknown synthetic lifecycle event")
        if not self.processor.take_ordered(
            capture or self.captures.take(BoundarySource.EVENT)
        ):
            return
        if event in {"lock", "sleep"}:
            self._blocked.add(event)
        elif event in {"unlock", "resume"}:
            self._blocked.discard("lock" if event == "unlock" else "sleep")
        self.gate.set_suspended(bool(self._blocked) or self._storage_failed)
        self.drain()

    def loss(self, capture: Capture | None = None) -> None:
        if not self.processor.take_ordered(
            capture or self.captures.take(BoundarySource.EVENT)
        ):
            return
        generation = self.gate.begin()
        if generation is not None:
            self.gate.interrupt(generation)
        self.drain()

    def tick(self) -> None:
        now, _ = self.clock.now()
        if self.schedule.due(now):
            self.collector.sample(BoundarySource.POLL)
        self.drain()
        self.checkpoint_timer()

    def foreground_event(self) -> None:
        self.collector.sample(BoundarySource.EVENT)
        self.drain()

    def drain(self) -> None:
        while True:
            generation = self.gate.begin()
            if generation != self._generation:
                self.processor.interrupt()
                self._generation = generation
            # Accept only the event's app and capture metadata. No SQLite under the gate lock.
            delivered = self.gate.deliver(self._receive)
            if self.processor.significant:
                self.flush()
            if not delivered:
                return

    def _receive(self, event: Observation) -> None:
        # Loss can arrive between begin() and deliver().
        if event.generation != self._generation:
            self.processor.interrupt()
            self._generation = event.generation
        self.processor.accept(event)

    def checkpoint_timer(self) -> None:
        now, _ = self.clock.now()
        if now - self._last_save >= 15 * SECOND:
            self.flush()

    def flush(self) -> None:
        capture = self.processor.checkpoint_capture
        if capture is None:
            return
        now, utc = self.clock.now()
        checkpoint = Checkpoint(capture.run_id, capture.sequence, capture.utc, utc)
        intervals = tuple(self.processor.pending.values())
        try:
            self._commit(checkpoint, intervals)
        except StorageError:
            self._storage_failed = True
            self.gate.set_suspended(True)
            self.processor.discard_pending()
            raise
        self.processor.saved()
        self._last_save = now

    def _commit(self, checkpoint: Checkpoint, intervals: tuple[Interval, ...]) -> None:
        try:
            self.writer.save_checkpoint(checkpoint, intervals)
        except CommitOutcomeUnknown:
            self.writer.reopen()
            if not self.writer.batch_committed(checkpoint, intervals):
                raise StorageError(
                    "Interval batch was not confirmed after reopening"
                ) from None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.gate.set_suspended(True)
            self.processor.interrupt()
            self.flush()
            if not self._storage_failed:
                self.writer.mark_clean_exit(self.processor.run_id)
        finally:
            if self._storage_failed:
                self.writer.close()
            else:
                self._privacy.close()
