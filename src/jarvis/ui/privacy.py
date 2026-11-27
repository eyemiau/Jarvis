import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon
from shiboken6 import delete

from jarvis.core.demo import DemoCore
from jarvis.storage.migrations import IncompatibleSchemaError
from jarvis.storage.writer import StorageError

QML = Path(__file__).with_name("Privacy.qml")
UNAVAILABLE = "Настройки приватности недоступны. Мониторинг заблокирован."


class PrivacyBridge(QObject):
    changed = Signal()
    result = Signal(object)

    def __init__(self, directory: Path):
        super().__init__()
        self.core = DemoCore(directory)
        self.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="privacy-core"
        )
        self._state = dict(
            ready=False,
            consent=False,
            review=False,
            enabled=False,
            private=False,
            titles=False,
            rules=[],
            notice="",
            sample="",
        )
        self._busy = False
        self.result.connect(self._apply, Qt.ConnectionType.QueuedConnection)
        self._submit("open", "")

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Slot(str, str)
    def command(self, name, value):
        if not self._busy and self._state["ready"]:
            self._submit(name, value)

    def _submit(self, name, value):
        self._busy = True
        self.changed.emit()
        self.executor.submit(self._run, name, value)

    def _run(self, name, value):
        try:
            state = self.core.execute(name, value)
        except StorageError, IncompatibleSchemaError, OSError:
            state = dict(
                ready=False,
                consent=False,
                review=False,
                enabled=False,
                private=False,
                titles=False,
                rules=[],
                notice=UNAVAILABLE,
                sample="",
            )
        self.result.emit(state)

    @Slot(object)
    def _apply(self, state):
        self._state = state
        self._busy = False
        self.changed.emit()

    def close(self):
        try:
            self.executor.submit(self.core.close).result()
        finally:
            self.executor.shutdown()


def run(directory: Path) -> int:
    app = QApplication([sys.argv[0]])
    has_tray = QSystemTrayIcon.isSystemTrayAvailable()
    app.setQuitOnLastWindowClosed(not has_tray)
    bridge = PrivacyBridge(directory)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("privacy", bridge)
    tray = QSystemTrayIcon(
        app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon), app
    )
    menu = QMenu()
    try:
        engine.load(QUrl.fromLocalFile(str(QML)))
        if not engine.rootObjects():
            return 1
        window = engine.rootObjects()[0]

        def show():
            window.show()
            window.raise_()
            window.requestActivate()

        status = menu.addAction("")
        status.setEnabled(False)
        notice = menu.addAction("")
        notice.setEnabled(False)
        menu.addAction("Открыть настройки приватности", show)
        monitor = menu.addAction(
            "",
            lambda: bridge.command(
                "pause" if bridge.state["enabled"] else "enable", ""
            ),
        )
        private = menu.addAction(
            "",
            lambda: bridge.command(
                "private_off" if bridge.state["private"] else "private_on", ""
            ),
        )
        menu.addAction("Выход", app.quit)

        def refresh():
            state = bridge.state
            if bridge.busy:
                label = "Применение…"
            elif not state["ready"]:
                label = "Мониторинг заблокирован"
            elif state["private"]:
                label = "Приватный режим"
            else:
                label = (
                    "Мониторинг включён" if state["enabled"] else "Мониторинг выключен"
                )
            status.setText(label)
            notice.setText(state["notice"])
            notice.setVisible(bool(state["notice"]))
            tray.setToolTip(f"JARVIS · Синтетический источник · {label}")
            monitor.setText("Пауза" if state["enabled"] else "Включить мониторинг")
            monitor.setEnabled(
                not bridge.busy
                and state["ready"]
                and state["consent"]
                and not state["private"]
            )
            private.setText(
                "Выйти из приватного режима"
                if state["private"]
                else "Включить приватный режим"
            )
            private.setEnabled(not bridge.busy and state["ready"])

        tray.setContextMenu(menu)
        bridge.changed.connect(refresh)
        refresh()
        if has_tray:
            tray.show()
        show()
        code = app.exec()
    finally:
        tray.hide()
        delete(engine)
        try:
            bridge.close()
        except StorageError:
            print(
                "JARVIS: сохранение настроек не подтверждено. При следующем запуске проверь согласие и исключения.",
                file=sys.stderr,
            )
            code = 1
    return code
