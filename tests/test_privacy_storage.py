import os
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from jarvis.core.privacy import RECOVERY, SAVE_ERROR, PrivacyController
from jarvis.storage import migrations
from jarvis.storage.writer import CommitOutcomeUnknown, DatabaseWriter, StorageError
from jarvis.tracking.collector import ActivityCollector, SyntheticAdapter


def test_migrate_v1_and_restart_with_restrictive_settings(tmp_path, monkeypatch):
    path = tmp_path / "settings.db"
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:1])
        with DatabaseWriter(path) as writer:
            run = writer.begin_run()
    c = PrivacyController(DatabaseWriter(path))
    for action in ("grant", "enable", "exclude", "private_on"):
        c.command(action, "demo.exe")
    c.close()
    c = PrivacyController(DatabaseWriter(path))
    try:
        assert c.writer.read_state().run_id == run.run_id
        assert (
            c.policy.consent
            and c.policy.private
            and c.policy.exclusions == {"demo.exe"}
        )
        c.command("enable")
        assert c.gate.begin() is None
        c.command("private_off")
        assert c.gate.begin() is None
        c.command("enable")
        assert c.gate.begin() is not None
    finally:
        c.close()
    c = PrivacyController(DatabaseWriter(path))
    assert c.policy.consent and not c.policy.private and not c.enabled
    c.close()


@pytest.mark.parametrize("committed", [False, True])
def test_uncertain_revocation_blocks_memory_and_recovery(
    tmp_path, monkeypatch, committed
):
    path = tmp_path / "settings.db"
    c = PrivacyController(DatabaseWriter(path))
    c.command("grant")
    c.command("enable")
    c.command("titles_on")
    save = c.writer.save_privacy

    def fail(token, policy):
        assert c.gate.begin() is None and not c.policy.consent
        assert not c.policy.titles and not policy.titles
        if committed:
            save(token, policy)
        raise CommitOutcomeUnknown("injected")

    monkeypatch.setattr(c.writer, "save_privacy", fail)
    c.command("revoke")
    assert c.failed and not c.policy.consent and c.notice == SAVE_ERROR
    c.command("enable")
    assert c.gate.begin() is None
    c.close()
    with closing(sqlite3.connect(path)) as reader:
        saved = reader.execute(
            "SELECT consent, titles FROM privacy_settings"
        ).fetchone()
        assert saved == (int(not committed), int(not committed))
    c = PrivacyController(DatabaseWriter(path))
    assert (
        c.notice == RECOVERY
        and c.review_required
        and not c.policy.consent
        and not c.policy.titles
        and c.policy.private
    )
    c.close()
    c = PrivacyController(DatabaseWriter(path))
    assert c.review_required
    c.command("private_off")
    c.command("enable")
    assert not c.enabled
    c.command("grant")
    assert not c.enabled and not c.review_required
    c.command("enable")
    assert c.enabled
    c.close()


def test_actual_write_lock_on_exclusion_keeps_gate_closed(tmp_path):
    path = tmp_path / "settings.db"
    c = PrivacyController(DatabaseWriter(path, busy_timeout_ms=10))
    c.command("grant")
    c.command("enable")
    with closing(sqlite3.connect(path, autocommit=True)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        c.command("exclude", "demo.exe")
        assert c.failed and c.notice == SAVE_ERROR and not c.enabled
        assert c.policy.exclusions == {"demo.exe"}
    c.close()
    c = PrivacyController(DatabaseWriter(path))
    assert c.review_required and not c.policy.consent
    c.close()


def test_crash_leaves_guard_armed(tmp_path):
    path = tmp_path / "settings.db"
    script = """
import os, sys
from pathlib import Path
from jarvis.core.privacy import PrivacyController
from jarvis.storage.writer import DatabaseWriter
c = PrivacyController(DatabaseWriter(Path(sys.argv[1])))
c.command("grant")
c.command("enable")
assert c.enabled
os._exit(37)
"""
    run = subprocess.run(
        [sys.executable, "-c", script, str(path)], cwd=tmp_path, timeout=10
    )
    assert run.returncode == 37
    c = PrivacyController(DatabaseWriter(path))
    assert c.review_required and not c.enabled and not c.policy.consent
    c.close()


def test_failed_relaxation_cannot_authorize_reads(tmp_path, monkeypatch):
    path = tmp_path / "settings.db"
    c = PrivacyController(DatabaseWriter(path))
    c.command("grant")
    c.command("private_on")

    def fail(token, updated):
        assert not updated.private
        assert c.policy.private and c.gate.begin() is None
        raise StorageError("injected")

    monkeypatch.setattr(c.writer, "save_privacy", fail)
    c.command("private_off")
    assert c.failed and c.policy.private and c.notice == SAVE_ERROR
    c.command("enable")
    assert c.gate.begin() is None
    c.close()


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM privacy_settings",
        "UPDATE privacy_settings SET exclusions='{}'",
        "UPDATE privacy_settings SET exclusions='broken'",
        "UPDATE privacy_settings SET exclusions='[33]'",
        "UPDATE privacy_settings SET exclusions='[\" BAD.EXE\"]'",
        "DROP TABLE privacy_settings",
    ],
)
def test_incomplete_or_damaged_privacy_policy_blocks_start(tmp_path, sql):
    with DatabaseWriter(tmp_path / "settings.db") as writer:
        writer._owned_connection().execute(sql)
        with pytest.raises(StorageError):
            PrivacyController(writer)


def test_observations_never_reach_files_or_diagnostics(tmp_path, caplog, capfd):
    path = tmp_path / "settings.db"
    c = PrivacyController(DatabaseWriter(path))
    adapter = SyntheticAdapter()
    collector = ActivityCollector(c.gate, adapter)
    rule = "user-configured-rule.exe"
    observed = "observation-only.exe"
    private_title = "secret-title-marker"
    adapter.switch(rule.upper(), private_title)
    for cmd in ("grant", "enable", "titles_on", "exclude"):
        c.command(cmd, rule)
    assert not collector.sample()
    adapter.switch(observed, private_title)
    assert collector.sample()
    c.command("private_on")
    assert not c.gate.deliver(lambda record: pytest.fail())

    def inspect_profile():
        for file in tmp_path.iterdir():
            if file.name.endswith("-shm") and os.name == "nt":
                continue  # The active SQLite shared-memory index is locked on Windows.
            data = file.read_bytes()
            for marker in (rule.upper(), observed, private_title):
                assert marker.encode() not in data
        with closing(sqlite3.connect(path)) as reader:
            rows = "\n".join(reader.iterdump())
            assert rule in rows
            assert all(
                marker not in rows for marker in (rule.upper(), observed, private_title)
            )

    inspect_profile()
    c.close()
    inspect_profile()
    log = caplog.text + "".join(capfd.readouterr())
    assert all(
        marker not in log for marker in (rule, rule.upper(), observed, private_title)
    )
