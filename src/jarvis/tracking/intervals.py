from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from jarvis.tracking.capture import SECOND, BoundarySource, Capture
from jarvis.tracking.privacy import Observation


class Origin(StrEnum):
    AUTOMATIC = "automatic"
    RECONSTRUCTED = "reconstructed"
    EDITED = "edited"
    MANUAL = "manual"


def missed_polls(delta_us: int) -> int | None:
    """None means the two captures cannot support continuity."""
    if 0 <= delta_us <= 7 * SECOND:
        return 0
    if 7 * SECOND < delta_us <= 12 * SECOND:
        return 1
    if 12 * SECOND < delta_us <= 17 * SECOND:
        return 2
    return None


@dataclass(frozen=True)
class Interval:
    start_sequence: int
    app_id: str
    start: datetime
    end: datetime
    duration_us: int
    origin: Origin
    boundary_source: BoundarySource


class IntervalProcessor:
    """Single Core owner. Only admissible observations enter this state machine."""

    def __init__(self, run_id: str, utc_floor: datetime | None = None):
        self.run_id = run_id
        self.utc_floor = utc_floor
        self.sequence = 0
        self._monotonic = -1
        self._previous: Capture | None = None
        self._app_id: str | None = None
        self._current: Interval | None = None
        self.pending: dict[int, Interval] = {}
        self.checkpoint_capture: Capture | None = None
        self.significant = False

    def interrupt(self) -> None:
        self._previous = None
        self._app_id = None
        self._current = None
        self.significant = True

    def discard_pending(self) -> None:
        self.interrupt()
        self.saved()

    def saved(self) -> None:
        self.pending.clear()
        self.checkpoint_capture = None
        self.significant = False

    def take_ordered(self, capture: Capture) -> bool:
        if capture.run_id != self.run_id or capture.sequence <= self.sequence:
            return False
        if capture.sequence != self.sequence + 1:
            self.interrupt()
        self.sequence = capture.sequence
        mono = capture.captured_at_monotonic
        if mono < self._monotonic:
            self.interrupt()
            return False
        self._monotonic = mono
        return True

    def accept(self, event: Observation) -> None:
        capture = event.capture
        if capture is None or not self.take_ordered(capture):
            return
        if self.utc_floor is not None and capture.utc < self.utc_floor:
            # Keep the high-water mark across a backwards wall-clock adjustment.
            self.interrupt()
            return

        previous = self._previous
        self.utc_floor = capture.utc
        self.checkpoint_capture = capture
        if previous is None:
            self.significant = True
        else:
            delta = capture.captured_at_monotonic - previous.captured_at_monotonic
            missed = missed_polls(delta)
            changed = self._app_id != event.app_id
            wall_delta = capture.utc - previous.utc
            if (
                missed is None
                or wall_delta != timedelta(microseconds=delta)
                or (changed and (missed != 0 or capture.source != BoundarySource.EVENT))
            ):
                self.interrupt()
            elif delta > 0:
                origin = Origin.RECONSTRUCTED if missed else Origin.AUTOMATIC
                self._extend(previous, capture, delta, origin)
            if changed:
                self._current = None
                self.significant = True
        self._previous = capture
        self._app_id = event.app_id

    def _extend(self, start: Capture, end: Capture, delta: int, origin: Origin) -> None:
        current = self._current
        if (
            current is not None
            and current.origin == origin
            and current.boundary_source == end.source
        ):
            interval = replace(
                current, end=end.utc, duration_us=current.duration_us + delta
            )
        else:
            assert self._app_id is not None
            interval = Interval(
                start.sequence,
                self._app_id,
                start.utc,
                end.utc,
                delta,
                origin,
                end.source,
            )
            self.significant = True
        self.pending[interval.start_sequence] = interval
        self._current = interval
