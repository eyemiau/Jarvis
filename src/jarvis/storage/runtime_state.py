from dataclasses import dataclass
from datetime import UTC, datetime


def as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Storage timestamps must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class Checkpoint:
    run_id: str
    sequence: int
    observed_at: datetime
    saved_at: datetime


@dataclass(frozen=True)
class RuntimeState:
    run_id: str
    clean_exit: bool
    checkpoint: Checkpoint | None


@dataclass(frozen=True)
class RunStart:
    run_id: str
    previous: RuntimeState | None


@dataclass(frozen=True)
class ObservationGap:
    start: datetime | None
    end: datetime | None


def recovery_gap(
    previous: RuntimeState | None, first_observation: datetime | None = None
) -> ObservationGap:
    checkpoint = previous.checkpoint if previous else None
    start = checkpoint.observed_at if checkpoint else None
    end = as_utc(first_observation) if first_observation is not None else None
    if start is not None and end is not None and end < start:
        # UTC cannot place these two runs on one continuous timeline.
        end = None
    return ObservationGap(start, end)
