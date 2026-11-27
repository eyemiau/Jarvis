from jarvis.tracking.privacy import Adapter, PrivacyGate, WindowRef


class SyntheticAdapter:
    """Each foreground lifetime gets its own token, even for the same app."""

    def __init__(self) -> None:
        self._window = (WindowRef(0, "demo.exe"), "Демонстрационное окно")

    def switch(self, app_id: str, title: str) -> None:
        self._window = (WindowRef(self._window[0].token + 1, app_id), title)

    def foreground(self) -> WindowRef:
        return self._window[0]

    def title_for(self, ref: WindowRef) -> str | None:
        current, title = self._window
        return title if ref is current else None


class ActivityCollector:
    def __init__(self, gate: PrivacyGate, adapter: Adapter) -> None:
        self.gate = gate
        self.adapter = adapter

    def sample(self) -> bool:
        generation = self.gate.begin()
        if generation is None:
            return False
        window = self.gate.identify(generation, self.adapter)
        if window is None:
            return False
        event = self.gate.observe(window, self.adapter)
        return event is not None and self.gate.publish(event)
