from pathlib import Path

from PySide6.QtCore import QLockFile

from jarvis.core.privacy import PrivacyController
from jarvis.storage.writer import DatabaseWriter, StorageError
from jarvis.tracking.collector import ActivityCollector, SyntheticAdapter
from jarvis.tracking.privacy import Observation


class DemoCore:
    """Only touched on the executor's single worker thread."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.profile_lock: QLockFile | None = None
        self.controller: PrivacyController | None = None
        self.last_sample = ""

    def open(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        # Protect this demo settings file from another live editor. A second
        # process must never mistake a live guard for crash recovery.
        self.profile_lock = QLockFile(str(self.directory / "privacy-demo.lock"))
        self.profile_lock.setStaleLockTime(0)
        if not self.profile_lock.tryLock(0):
            raise StorageError("Demo profile is busy")
        writer = DatabaseWriter(self.directory / "privacy-demo.sqlite3")
        try:
            self.controller = PrivacyController(writer)
        except BaseException:
            writer.close()
            raise
        self.collector = ActivityCollector(self.controller.gate, SyntheticAdapter())

    def receive(self, event: Observation) -> None:
        # Only fixed status text crosses the queued Qt signal.
        self.last_sample = (
            "Пропущено через фильтр с заголовком"
            if event.title is not None
            else "Пропущено через фильтр без заголовка"
        )

    def execute(self, name: str, value: str) -> dict:
        if name == "open":
            self.open()
        controller = self.controller
        if controller is None:
            raise StorageError("Demo is unavailable")
        if name == "sample":
            self.last_sample = "Наблюдение заблокировано"
            if self.collector.sample():
                controller.gate.deliver(self.receive)
        elif name != "open":
            self.last_sample = ""
            controller.command(name, value)
        policy = controller.policy
        return dict(
            ready=not controller.failed,
            consent=policy.consent,
            review=controller.review_required,
            private=policy.private,
            titles=policy.titles,
            enabled=controller.enabled,
            rules=sorted(policy.exclusions),
            notice=controller.notice,
            sample=self.last_sample,
        )

    def close(self) -> None:
        try:
            if self.controller is not None:
                self.controller.close()
                if self.controller.failed:
                    raise StorageError("Privacy settings persistence was not confirmed")
        finally:
            if self.profile_lock is not None and self.profile_lock.isLocked():
                self.profile_lock.unlock()
