from dataclasses import replace
from uuid import uuid4

from jarvis.storage.writer import DatabaseWriter, StorageError
from jarvis.tracking.privacy import Policy, PrivacyGate, application_id

SAVE_ERROR = (
    "Мониторинг остановлен. Сохранение изменения не подтверждено. "
    "После перезапуска проверь согласие и список исключений."
)
RECOVERY = (
    "Предыдущий запуск завершился без подтверждения настроек. "
    "Проверь и при необходимости восстанови исключения перед повторным согласием."
)


class PrivacyController:
    """Commands are serialized by Core. The collector can run concurrently."""

    def __init__(self, writer: DatabaseWriter) -> None:
        self.writer = writer
        self.token = uuid4().hex
        self.gate = PrivacyGate()
        self.policy, self.review_required = writer.open_privacy(self.token)
        self.enabled = False
        self.failed = False
        self.notice = RECOVERY if self.review_required else ""

    def command(self, name: str, value: str = "") -> None:
        if self.failed:
            return
        policy = self.policy
        if name == "enable":
            if not self.enabled and policy.consent and not policy.private:
                self._apply(policy, True)
            return
        if name == "pause":
            self._apply(policy, False)
            return
        if name == "revoke":
            updated = replace(policy, consent=False, titles=False)
        elif name == "grant":
            updated = replace(policy, consent=True)
        elif name in {"private_on", "private_off"}:
            updated = replace(policy, private=name == "private_on")
        elif name in {"titles_on", "titles_off"}:
            updated = replace(policy, titles=name == "titles_on")
        elif name in {"exclude", "include"}:
            try:
                rule = {application_id(value)}
            except ValueError:
                self.notice = (
                    "Введи идентификатор приложения длиной от 1 до 256 символов."
                )
                if self.review_required:
                    self.notice += " " + RECOVERY
                return
            rules = policy.exclusions
            updated = replace(
                policy, exclusions=rules | rule if name == "exclude" else rules - rule
            )
        else:
            raise ValueError("Unknown privacy command")
        if updated == policy:
            return

        enabled = self.enabled
        restrictive = name in {"revoke", "private_on", "titles_off", "exclude"}
        if restrictive:
            self._apply(updated, False)
        try:
            self.writer.save_privacy(self.token, updated)
        except StorageError:
            self._apply(self.policy, False)
            self.failed = True
            self.notice = SAVE_ERROR
            return
        self._apply(updated, enabled and updated.consent and not updated.private)
        if name == "grant":
            self.review_required = False
        self.notice = RECOVERY if self.review_required else ""

    def _apply(self, policy: Policy, enabled: bool) -> None:
        self.gate.configure(policy, enabled)
        self.policy = policy
        self.enabled = enabled

    def close(self) -> None:
        self._apply(self.policy, False)
        try:
            if not self.failed and not self.review_required:
                self.writer.finish_privacy(self.token)
        finally:
            self.writer.close()
