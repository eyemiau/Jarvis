import os
import subprocess
import sys
from textwrap import dedent

import pytest
from PySide6.QtCore import QEventLoop, QMetaObject, QObject, QTimer
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from jarvis.ui import app as spike

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(
        sys.platform != "win32", reason="Requires Windows message queues"
    ),
]


@pytest.fixture
def qt_app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def test_qml_loads_from_another_directory_and_exchanges_signals(
    qt_app, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    bridge = spike.SpikeBridge()
    window = spike.SpikeWindow(bridge)
    try:
        bridge.loop.start()
        window.show()
        root = window.engine.rootObjects()[0]
        button = root.findChild(QQuickItem, "sendEventButton")
        label = root.findChild(QObject, "eventLabel")
        assert "ожидание" in label.property("text")
        assert QTest.qWaitForWindowExposed(root, 3000)
        wait = QEventLoop()
        timer = QTimer(wait)
        timer.setSingleShot(True)
        timer.timeout.connect(wait.quit)
        bridge.eventTextChanged.connect(wait.quit)
        assert QMetaObject.invokeMethod(button, "click")
        timer.start(3000)
        wait.exec()
        assert "test-app-a" in label.property("text")
        root.close()
        assert not root.isVisible()
        window.show()
        assert window.engine.rootObjects()[0] is root
        assert root.isVisible()
        root.close()
        assert not list(tmp_path.iterdir())
    finally:
        bridge.loop.stop()
        window.dispose()


def test_qml_loading_error_is_reported(qt_app, tmp_path):
    bridge = spike.SpikeBridge()
    window = spike.SpikeWindow(bridge, tmp_path / "missing.qml")
    try:
        with pytest.raises(RuntimeError, match=r"Could not load QML:.*missing\.qml"):
            window.show()
    finally:
        window.dispose()


def test_tray_unavailable_exits_safely(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "jarvis", "--ui-spike"],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert "system tray is unavailable" in result.stderr
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("exit_with_window_open", [False, True])
def test_native_tray_lifecycle(tmp_path, exit_with_window_open):
    script = dedent("""
        import sys
        import threading
        import traceback

        from PySide6.QtCore import QTimer, qInstallMessageHandler
        from PySide6.QtWidgets import QApplication, QSystemTrayIcon
        from shiboken6 import isValid

        from jarvis.ui import app as spike

        original = spike.SpikeWindow
        states = []
        engines = []
        roots = []

        def report_qt_message(_mode, _context, message):
            print(message, file=sys.stderr, flush=True)

        qInstallMessageHandler(report_qt_message)

        class ObservedWindow(original):
            def __init__(self, bridge):
                super().__init__(bridge)
                # Keep the wrapper alive to check shutdown is independent of Python GC.
                engines.append(self.engine)
                QTimer.singleShot(0, self.exercise)

            def exercise(self):
                app = QApplication.instance()
                try:
                    tray = app.findChild(QSystemTrayIcon)
                    assert tray.isVisible()
                    open_action, exit_action = tray.contextMenu().actions()
                    open_action.trigger()
                    root = self.engine.rootObjects()[0]
                    roots.append(root)
                    assert root.isVisible()
                    root.close()
                    assert not root.isVisible() and tray.isVisible()
                    open_action.trigger()
                    assert self.engine.rootObjects()[0] is root and root.isVisible()
                    if sys.argv[1] == "hidden":
                        root.close()
                    states.append("passed")
                    QTimer.singleShot(0, exit_action.trigger)
                except Exception:
                    traceback.print_exc()
                    app.exit(3)

        spike.SpikeWindow = ObservedWindow
        status = spike.run()
        assert status == 0 and states == ["passed"]
        assert all(t.name != "jarvis-windows-spike" for t in threading.enumerate())
        assert not isValid(engines[0]), "QML engine survived UI shutdown"
        assert not isValid(roots[0]), "QML root survived UI shutdown"
        """)
    result = subprocess.run(
        [sys.executable, "-c", script, "open" if exit_with_window_open else "hidden"],
        env={**os.environ, "QT_QPA_PLATFORM": "windows"},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "TypeError" not in result.stderr, result.stderr
    assert not list(tmp_path.iterdir())
