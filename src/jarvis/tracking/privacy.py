from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from threading import Lock
from typing import Protocol

from jarvis.tracking.capture import BoundarySource, Capture, CaptureSequence


def application_id(value: str) -> str:
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("Invalid application identifier")
    value = value.strip().casefold()
    if not 1 <= len(value) <= 256:
        raise ValueError("Invalid application identifier")
    return value


@dataclass(frozen=True)
class Policy:
    consent: bool = False
    private: bool = False
    titles: bool = False
    exclusions: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if isinstance(self.exclusions, str):
            raise ValueError("Expected a collection of application identifiers")
        rules = frozenset(application_id(rule) for rule in self.exclusions)
        object.__setattr__(self, "exclusions", rules)


@dataclass(frozen=True)
class WindowRef:
    token: int
    app_id: str


class Adapter(Protocol):
    def foreground(self) -> WindowRef | None: ...
    def title_for(self, ref: WindowRef) -> str | None: ...


@dataclass(frozen=True)
class IdentifiedWindow:
    generation: int
    ref: WindowRef
    capture: Capture | None = None


@dataclass(frozen=True)
class Observation:
    generation: int
    app_id: str
    title: str | None
    capture: Capture | None = None


class PrivacyGate:
    """The same lock orders adapter reads, queue operations, delivery and revocation."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._generation = 0
        self._policy = Policy()
        self._enabled = False
        self._suspended = False
        self._queue: deque[Observation] = deque(maxlen=32)

    def configure(self, policy: Policy, enabled: bool) -> None:
        with self._lock:
            self._invalidate()
            self._policy = policy
            self._enabled = enabled and policy.consent and not policy.private

    def begin(self) -> int | None:
        with self._lock:
            return self._generation if self._enabled and not self._suspended else None

    def set_suspended(self, suspended: bool) -> None:
        with self._lock:
            if self._suspended != suspended:
                self._suspended = suspended
                self._invalidate()

    def interrupt(self, generation: int) -> None:
        """Out-of-band loss barrier, including observations still in flight."""
        with self._lock:
            if self._valid(generation):
                self._invalidate()

    def _invalidate(self) -> None:
        self._generation += 1
        self._queue.clear()

    def identify(
        self,
        generation: int,
        adapter: Adapter,
        captures: CaptureSequence | None = None,
        source: BoundarySource = BoundarySource.POLL,
    ) -> IdentifiedWindow | None:
        with self._lock:
            if not self._valid(generation):
                return None
            capture = captures.take(source) if captures is not None else None
            ref = adapter.foreground()
            if ref is None or self._allowed_id(ref.app_id) is None:
                return None
            return IdentifiedWindow(generation, ref, capture)

    def observe(self, window: IdentifiedWindow, adapter: Adapter) -> Observation | None:
        with self._lock:
            ref = window.ref
            if not self._valid(window.generation):
                return None
            app_id = self._allowed_id(ref.app_id)
            if app_id is None:
                return None
            title = None
            if self._policy.titles:
                # The adapter resolves this exact reference, including its lifetime.
                title = adapter.title_for(ref)
                if title is None:
                    return None
            return Observation(window.generation, app_id, title, window.capture)

    def publish(self, observation: Observation) -> bool:
        with self._lock:
            if not self._valid(observation.generation) or (
                observation.title is not None and not self._policy.titles
            ):
                return False
            app_id = self._allowed_id(observation.app_id)
            if app_id is None:
                return False
            if len(self._queue) == self._queue.maxlen:
                self._invalidate()
                return False
            self._queue.append(replace(observation, app_id=app_id))
            return True

    def deliver(self, receive: Callable[[Observation], None]) -> bool:
        # Receiver must finish synchronously, without I/O, re-entry or another queue.
        with self._lock:
            if not self._queue:
                return False
            event = self._queue.popleft()
            if not self._valid(event.generation):
                return False
            receive(event)
            return True

    def _valid(self, generation: int) -> bool:
        return self._enabled and not self._suspended and self._generation == generation

    def _allowed_id(self, value: str) -> str | None:
        try:
            app_id = application_id(value)
        except ValueError:
            return None
        return None if app_id in self._policy.exclusions else app_id
