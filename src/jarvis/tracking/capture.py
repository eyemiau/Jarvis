from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import Lock
from typing import Protocol

SECOND = 1_000_000  # integer microseconds
POLL_PERIOD = 5 * SECOND


class BoundarySource(StrEnum):
    POLL = "poll"
    EVENT = "event"


class Clock(Protocol):
    def now(self) -> tuple[int, datetime]: ...


class FakeClock:
    """Paired capture readings for deterministic synthetic runs."""

    def __init__(self, utc: datetime = datetime(2026, 1, 1, tzinfo=UTC)):
        self.monotonic = 0
        self.utc = utc

    def now(self) -> tuple[int, datetime]:
        return self.monotonic, self.utc

    def advance(self, microseconds: int) -> None:
        if microseconds < 0:
            raise ValueError("Monotonic clock cannot go backwards")
        self.monotonic += microseconds
        self.utc += timedelta(microseconds=microseconds)


@dataclass(frozen=True)
class Capture:
    run_id: str
    sequence: int
    captured_at_monotonic: int
    utc: datetime
    source: BoundarySource


class CaptureSequence:
    def __init__(self, run_id: str, clock: Clock):
        self.run_id = run_id
        self.clock = clock
        self._sequence = 0
        self._lock = Lock()

    def take(self, source: BoundarySource) -> Capture:
        with self._lock:
            mono, utc = self.clock.now()
            if utc.utcoffset() is None:
                raise ValueError("Capture clock must provide timezone-aware UTC")
            self._sequence += 1
            return Capture(
                self.run_id, self._sequence, mono, utc.astimezone(UTC), source
            )


class PollSchedule:
    """Consume at most one due poll. Missed deadlines are never replayed."""

    def __init__(self, start: int):
        self.next_deadline = start

    def due(self, now: int) -> bool:
        if now < self.next_deadline:
            return False
        periods = (now - self.next_deadline) // POLL_PERIOD + 1
        self.next_deadline += periods * POLL_PERIOD
        return True
