import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from textwrap import dedent
from threading import Event

import pytest

from jarvis.storage.runtime_state import Checkpoint, ObservationGap, recovery_gap
from jarvis.storage.writer import (
    CommitOutcomeUnknown,
    DatabaseWriter,
    StaleWriteError,
    StorageError,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


class FakeClock:
    def __init__(self):
        self.utc = START
        self.sequence = 0

    def observe(self, run_id, *, wall_seconds=1):
        self.utc += timedelta(seconds=wall_seconds)
        self.sequence += 1
        return Checkpoint(run_id, self.sequence, self.utc, self.utc)


def test_checkpoint_provenance_survives_repeated_restarts(tmp_path):
    path = tmp_path / "runtime.db"
    clock = FakeClock()
    with DatabaseWriter(path) as writer:
        first = writer.begin_run()
        assert first.previous is None
        assert recovery_gap(first.previous) == ObservationGap(None, None)
        saved = clock.observe(first.run_id)
        writer.save_checkpoint(saved)

    with DatabaseWriter(path) as writer:
        second = writer.begin_run()
        assert second.previous.run_id == first.run_id
        assert not second.previous.clean_exit
        assert second.previous.checkpoint == saved

    with DatabaseWriter(path) as writer:
        third = writer.begin_run()
        assert third.previous.run_id == second.run_id
        assert third.previous.checkpoint == saved
        assert third.previous.checkpoint.run_id == first.run_id
        assert recovery_gap(third.previous) == ObservationGap(saved.observed_at, None)
        fresh = FakeClock().observe(third.run_id, wall_seconds=60)
        assert recovery_gap(third.previous, fresh.observed_at) == ObservationGap(
            saved.observed_at, fresh.observed_at
        )
        assert recovery_gap(third.previous, START) == ObservationGap(
            saved.observed_at, None
        )
        with pytest.raises(StaleWriteError):
            writer.save_checkpoint(clock.observe(first.run_id, wall_seconds=120))
        assert writer.read_state().checkpoint == saved
        writer.save_checkpoint(fresh)
        writer.mark_clean_exit(third.run_id)
        writer.mark_clean_exit(third.run_id)
        with pytest.raises(StaleWriteError):
            writer.save_checkpoint(replace(fresh, sequence=2))

    with DatabaseWriter(path) as writer:
        previous = writer.begin_run().previous
        assert previous.clean_exit
        assert previous.checkpoint == fresh


def test_sequence_wins_over_wall_clock_and_utc_is_normalized(tmp_path):
    with DatabaseWriter(tmp_path / "runtime.db") as writer:
        run = writer.begin_run()
        clock = FakeClock()
        earlier = clock.observe(run.run_id)
        later = clock.observe(run.run_id, wall_seconds=-10)
        offset = timezone(timedelta(hours=8))
        writer.save_checkpoint(earlier)
        writer.save_checkpoint(
            replace(later, observed_at=later.observed_at.astimezone(offset))
        )
        assert later.observed_at < earlier.observed_at
        assert writer.read_state().checkpoint == later
        assert writer.read_state().checkpoint.observed_at.tzinfo is UTC
        for stale in (earlier, later):
            with pytest.raises(StaleWriteError):
                writer.save_checkpoint(stale)
        with pytest.raises(ValueError, match="timezone-aware"):
            writer.save_checkpoint(replace(later, observed_at=datetime(2026, 1, 1)))
        assert writer.read_state().checkpoint == later


def test_wal_reader_keeps_its_snapshot_and_cannot_use_writer(tmp_path):
    path = tmp_path / "runtime.db"
    snapshot_ready = Event()
    commit_done = Event()

    with DatabaseWriter(path) as writer:
        run = writer.begin_run()
        clock = FakeClock()
        writer.save_checkpoint(clock.observe(run.run_id))

        def read_concurrently():
            with pytest.raises(StorageError, match="owning thread"):
                writer.mark_clean_exit(run.run_id)
            with closing(
                sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            ) as reader:
                reader.execute("BEGIN")
                query = "SELECT checkpoint_sequence FROM runtime_state"
                assert reader.execute(query).fetchone() == (1,)
                snapshot_ready.set()
                assert commit_done.wait(5)
                assert reader.execute(query).fetchone() == (1,)
                reader.rollback()
                assert reader.execute(query).fetchone() == (2,)

        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(read_concurrently)
            try:
                assert snapshot_ready.wait(5)
                writer.save_checkpoint(clock.observe(run.run_id))
            finally:
                commit_done.set()
            result.result(timeout=5)


def test_write_errors_keep_previous_checkpoint_and_hide_sqlite_payload(tmp_path):
    path = tmp_path / "runtime.db"
    with DatabaseWriter(path, busy_timeout_ms=40) as writer:
        run = writer.begin_run()
        clock = FakeClock()
        before = clock.observe(run.run_id)
        following = clock.observe(run.run_id)
        writer.save_checkpoint(before)

        with closing(sqlite3.connect(path, autocommit=True)) as competitor:
            competitor.execute("BEGIN IMMEDIATE")
            with pytest.raises(StorageError, match="start SQLite transaction") as busy:
                writer.save_checkpoint(following)
            assert busy.value.sqlite_error_code == sqlite3.SQLITE_BUSY
            competitor.execute("ROLLBACK")
            competitor.execute("""
                CREATE TRIGGER reject_update BEFORE UPDATE ON runtime_state
                BEGIN SELECT RAISE(ABORT, 'synthetic private payload'); END
            """)
            with pytest.raises(StorageError, match="^SQLite write failed$") as failure:
                writer.save_checkpoint(following)
            assert failure.value.__suppress_context__
            assert writer.read_state().checkpoint == before
            competitor.execute("DROP TRIGGER reject_update")
        writer.save_checkpoint(following)
        assert writer.read_state().checkpoint == following


def test_uncertain_commit_requires_reopening_to_confirm_state(tmp_path, monkeypatch):
    path = tmp_path / "runtime.db"
    real_connect = sqlite3.connect

    class UncertainConnection(sqlite3.Connection):
        fail_after_commit = False

        def execute(self, sql, parameters=(), /):
            result = super().execute(sql, parameters)
            if self.fail_after_commit and sql == "COMMIT":
                raise sqlite3.OperationalError(
                    "synthetic loss of commit acknowledgement"
                )
            return result

    with monkeypatch.context() as patch:
        patch.setattr(
            sqlite3,
            "connect",
            lambda *a, **kw: real_connect(*a, factory=UncertainConnection, **kw),
        )
        with DatabaseWriter(path) as writer:
            run = writer.begin_run()
            expected = FakeClock().observe(run.run_id)
            writer._owned_connection().fail_after_commit = True
            with pytest.raises(CommitOutcomeUnknown, match="reopen"):
                writer.save_checkpoint(expected)
            with pytest.raises(StorageError, match="closed"):
                writer.read_state()
    with DatabaseWriter(path) as writer:
        assert writer.read_state().checkpoint == expected


@pytest.mark.parametrize(
    ("stage", "expected_sequence"), [("committed", 2), ("pending", 1)]
)
def test_abrupt_child_exit_recovers_committed_state(tmp_path, stage, expected_sequence):
    path = tmp_path / "runtime.db"
    with DatabaseWriter(path) as writer:
        run = writer.begin_run()
        writer.save_checkpoint(Checkpoint(run.run_id, 1, START, START))

    script = dedent("""
        import os
        import sqlite3
        import sys
        from datetime import UTC, datetime
        from pathlib import Path

        from jarvis.storage.runtime_state import Checkpoint
        from jarvis.storage.writer import DatabaseWriter

        class AbruptConnection(sqlite3.Connection):
            exit_before_commit = False

            def execute(self, sql, parameters=(), /):
                if self.exit_before_commit and sql == "COMMIT":
                    assert self.in_transaction
                    assert self.execute(
                        "SELECT checkpoint_sequence FROM runtime_state"
                    ).fetchone() == (2,)
                    os._exit(17)
                return super().execute(sql, parameters)

        connect = sqlite3.connect
        sqlite3.connect = lambda *a, **kw: connect(*a, factory=AbruptConnection, **kw)
        path, run_id, stage = sys.argv[1:]
        writer = DatabaseWriter(Path(path))
        writer._owned_connection().exit_before_commit = stage == "pending"
        event = datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC)
        writer.save_checkpoint(Checkpoint(run_id, 2, event, event))
        os._exit(18)
        """)
    child = subprocess.run(
        [sys.executable, "-c", script, str(path), run.run_id, stage],
        cwd=tmp_path,
        capture_output=True,
        timeout=10,
    )
    assert child.returncode == (18 if stage == "committed" else 17), child.stderr

    with DatabaseWriter(path) as writer:
        state = writer.read_state()
        assert state.run_id == run.run_id
        assert not state.clean_exit
        assert state.checkpoint.run_id == run.run_id
        assert state.checkpoint.sequence == expected_sequence
        assert state.checkpoint.observed_at == START + timedelta(
            seconds=expected_sequence - 1
        )
        assert state.checkpoint.saved_at == state.checkpoint.observed_at
        assert writer._owned_connection().execute(
            "PRAGMA integrity_check"
        ).fetchone() == ("ok",)
