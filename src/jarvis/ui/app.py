import sys
from itertools import cycle
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon
from shiboken6 import delete

from jarvis.platform.windows import SyntheticEvent, WindowsMessageLoop

MAIN_QML = Path(__file__).with_name("Main.qml")
EVENT_LABELS = {
    SyntheticEvent.APP_A: "test-app-a",
    SyntheticEvent.APP_B: "test-app-b",
    SyntheticEvent.LOCK: "Блокировка",
    SyntheticEvent.SLEEP: "Сон",
    SyntheticEvent.RESUME: "Возобновление",
}


class SpikeBridge(QObject):
    eventTextChanged = Signal()
    eventReceived = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.loop = WindowsMessageLoop(self.eventReceived.emit)
        self._events = cycle(SyntheticEvent)
        self._event_text = "ожидание"
        self.eventReceived.connect(self.applyEvent, Qt.ConnectionType.QueuedConnection)

    @Property(str, notify=eventTextChanged)
    def eventText(self) -> str:
        return self._event_text

    @Slot()
    def sendNextEvent(self) -> None:
        try:
            self.loop.send(next(self._events))
        except (OSError, RuntimeError) as error:
            self._event_text = f"Ошибка адаптера: {error}"
            self.eventTextChanged.emit()

    @Slot(int)
    def applyEvent(self, event: int) -> None:
        self._event_text = EVENT_LABELS[SyntheticEvent(event)]
        self.eventTextChanged.emit()


class SpikeWindow:
    def __init__(self, bridge: SpikeBridge, qml_path: Path = MAIN_QML) -> None:
        self.engine = QQmlApplicationEngine()
        self.engine.rootContext().setContextProperty("spikeBridge", bridge)
        self.qml_path = qml_path

    def show(self) -> None:
        if not self.engine.rootObjects():
            self.engine.load(QUrl.fromLocalFile(str(self.qml_path)))
        roots = self.engine.rootObjects()
        if not roots:
            raise RuntimeError(f"Could not load QML: {self.qml_path}")
        window = roots[0]
        window.show()
        window.raise_()
        window.requestActivate()

    def dispose(self) -> None:
        delete(self.engine)


def run() -> int:
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("JARVIS: Windows system tray is unavailable.", file=sys.stderr)
        return 1

    bridge = SpikeBridge()
    window = SpikeWindow(bridge)
    icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("JARVIS — мониторинг выключен")
    menu = QMenu()
    tray.setContextMenu(menu)

    def show_window() -> None:
        try:
            window.show()
        except RuntimeError as error:
            print(f"JARVIS: {error}", file=sys.stderr)
            app.exit(1)

    menu.addAction("Открыть", show_window)
    menu.addAction("Выход", app.quit)
    status = 1
    try:
        bridge.loop.start()
        tray.show()
        status = app.exec()
    except (OSError, RuntimeError, TimeoutError) as error:
        print(f"JARVIS: {error}", file=sys.stderr)
    finally:
        tray.hide()
        try:
            bridge.loop.stop()
        except (OSError, RuntimeError, TimeoutError) as error:
            print(f"JARVIS: {error}", file=sys.stderr)
            status = 1
        finally:
            # QML bindings need the bridge until the engine destroys its root objects.
            window.dispose()
    return status
