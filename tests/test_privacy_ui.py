import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from textwrap import dedent

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from jarvis.core.privacy import SAVE_ERROR
from jarvis.storage.writer import StorageError
from jarvis.ui.privacy import UNAVAILABLE, PrivacyBridge


def wait_for_result(bridge):
    if bridge.busy:
        loop = QEventLoop()
        timer = QTimer(loop)
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        bridge.changed.connect(loop.quit)
        timer.start(4000)
        loop.exec()
    assert not bridge.busy


def test_bridge_reports_unavailable_profile(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "not-a-directory"
    path.touch()
    bridge = PrivacyBridge(path)
    try:
        wait_for_result(bridge)
        assert (
            app and not bridge.state["ready"] and bridge.state["notice"] == UNAVAILABLE
        )
        bridge.command("enable", "")
        assert not bridge.busy and not bridge.state["enabled"]
    finally:
        bridge.close()


def test_second_profile_editor_cannot_disarm_recovery_and_write_error_is_visible(
    tmp_path,
):
    app = QApplication.instance() or QApplication([])
    bridge = PrivacyBridge(tmp_path)
    wait_for_result(bridge)
    assert app and bridge.state["ready"]
    other = PrivacyBridge(tmp_path)
    wait_for_result(other)
    assert not other.state["ready"]
    other.close()
    for name in ("grant", "enable"):
        bridge.command(name, "")
        wait_for_result(bridge)
    assert bridge.state["enabled"]
    with closing(
        sqlite3.connect(tmp_path / "privacy-demo.sqlite3", autocommit=True)
    ) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        bridge.command("revoke", "")
        assert bridge.busy
        wait_for_result(bridge)
    assert (
        not bridge.state["ready"]
        and not bridge.state["enabled"]
        and not bridge.state["consent"]
    )
    assert bridge.state["notice"] == SAVE_ERROR
    with pytest.raises(StorageError):
        bridge.close()


@pytest.mark.windows
def test_native_privacy_qml_and_tray(tmp_path):
    script = dedent("""
        import sys
        from pathlib import Path
        from PySide6.QtCore import QObject, QMetaObject, QTimer
        from PySide6.QtWidgets import QApplication, QSystemTrayIcon
        from jarvis.ui import privacy

        original = privacy.PrivacyBridge
        steps = []
        class ExercisedBridge(original):
            def __init__(self, directory):
                super().__init__(directory)
                self.changed.connect(self.schedule)

            def schedule(self):
                if not self.busy:
                    QTimer.singleShot(0, self.step)

            def step(self):
                app = QApplication.instance()
                try:
                    window = next(w for w in app.topLevelWindows() if w.title() == "JARVIS — приватность")
                    tray = app.findChild(QSystemTrayIcon)
                    assert tray.isVisible() and "Синтетический" in tray.toolTip()
                    def click(name):
                        item = window.findChild(QObject, name)
                        assert item and item.property("enabled")
                        assert QMetaObject.invokeMethod(item, "click")
                    index = len(steps)
                    steps.append(index)
                    if index == 0:
                        assert self.state["ready"] and not self.state["consent"]
                        click("consentButton")
                    elif index == 1:
                        assert self.state["consent"] and not self.state["enabled"]
                        click("monitorButton")
                    elif index == 2:
                        assert self.state["enabled"]
                        click("titlePermission")
                    elif index == 3:
                        assert self.state["titles"]
                        click("sampleButton")
                    elif index == 4:
                        assert self.state["sample"].endswith("с заголовком")
                        window.close()
                        assert not window.isVisible()
                        actions = {a.text(): a for a in tray.contextMenu().actions()}
                        actions["Пауза"].trigger()
                    elif index == 5:
                        assert not self.state["enabled"] and "выключен" in tray.toolTip()
                        actions = {a.text(): a for a in tray.contextMenu().actions()}
                        actions["Открыть настройки приватности"].trigger()
                        assert window.isVisible()
                        actions["Выход"].trigger()
                except BaseException:
                    import traceback
                    traceback.print_exc()
                    app.exit(3)

        privacy.PrivacyBridge = ExercisedBridge
        assert privacy.run(Path(sys.argv[1])) == 0
        assert len(steps) == 6
    """)
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "profile")],
        cwd=tmp_path,
        env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "TypeError" not in result.stderr and "ReferenceError" not in result.stderr
