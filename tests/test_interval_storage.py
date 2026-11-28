import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import timedelta
from textwrap import dedent

import pytest

from jarvis.core.intervals import IntervalSession
from jarvis.core.privacy import PrivacyController
from jarvis.storage import migrations
from jarvis.storage.runtime_state import Checkpoint
from jarvis.storage.writer import DatabaseWriter, StorageError
from jarvis.tracking.capture import SECOND, BoundarySource, FakeClock
from jarvis.tracking.collector import SyntheticAdapter
from jarvis.tracking.intervals import Interval, Origin


def pair(path):
    with closing(sqlite3.connect(path)) as db:
        return (
            db.execute(
                "SELECT checkpoint_sequence, observed_at_utc FROM runtime_state"
            ).fetchone(),
            db.execute(
                "SELECT duration_us,end_utc FROM activity_intervals ORDER BY start_utc"
            ).fetchall(),
        )


def test_migration_from_v2_preserves_privacy_and_checkpoint(tmp_path, monkeypatch):
    path = tmp_path / "v2.db"
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:2])
        with DatabaseWriter(path) as writer:
            now = FakeClock().utc
            checkpoint = Checkpoint(writer.begin_run().run_id, 7, now, now)
            writer.save_checkpoint(checkpoint)
            privacy = PrivacyController(writer)
            for name in ("grant", "titles_on", "exclude", "private_on"):
                privacy.command(name, "DEMO.EXE")
            privacy.close()
    with DatabaseWriter(path) as writer:
        assert writer.read_state().checkpoint == checkpoint
        privacy = PrivacyController(writer)
        assert (
            privacy.policy.consent and privacy.policy.titles and privacy.policy.private
        )
        assert privacy.policy.exclusions == {"demo.exe"} and not privacy.enabled
        assert writer._owned_connection().execute("PRAGMA user_version").fetchone() == (
            3,
        )
        assert pair(path)[1] == []
        privacy.close()


@pytest.mark.parametrize("committed", [False, True])
def test_actual_process_death_at_interval_commit(tmp_path, committed):
    script = dedent("""
        import os, sqlite3, sys
        from pathlib import Path
        from jarvis.core.intervals import IntervalSession
        from jarvis.storage.writer import DatabaseWriter
        from jarvis.tracking.capture import FakeClock, SECOND
        from jarvis.tracking.collector import SyntheticAdapter

        class Abrupt(sqlite3.Connection):
            armed = False
            def execute(self, sql, parameters=(), /):
                if self.armed and sql == "COMMIT":
                    assert super().execute("SELECT checkpoint_sequence FROM runtime_state").fetchone() == (3,)
                    assert super().execute("SELECT duration_us FROM activity_intervals").fetchone() == (10*SECOND,)
                    if sys.argv[2] == "after":
                        super().execute(sql)
                    os._exit(71)
                return super().execute(sql, parameters)

        connect = sqlite3.connect
        sqlite3.connect = lambda *a, **kw: connect(*a, factory=Abrupt, **kw)
        writer = DatabaseWriter(Path(sys.argv[1]))
        clock = FakeClock()
        s = IntervalSession(writer, clock, SyntheticAdapter())
        s.command("grant")
        s.command("enable")
        for delta in (0,5,5):
            clock.advance(delta*SECOND)
            s.tick()
        writer._owned_connection().armed = True
        s.flush()
    """)
    path = tmp_path / "crash.db"
    child = subprocess.run(
        [sys.executable, "-c", script, str(path), "after" if committed else "before"],
        cwd=tmp_path,
        capture_output=True,
        timeout=10,
    )
    assert child.returncode == 71, child.stderr
    (sequence, observed), intervals = pair(path)
    assert sequence == (3 if committed else 2)
    assert intervals == [((10 if committed else 5) * SECOND, observed)]
    # New monotonic origin. Even the same app a second later cannot bridge runs.
    clock = FakeClock(FakeClock().utc + timedelta(seconds=11))
    with DatabaseWriter(path) as writer:
        old = writer.read_state().checkpoint
        s = IntervalSession(writer, clock, SyntheticAdapter())
        assert writer.read_state().checkpoint == old
        s.tick()
        assert writer.read_state().checkpoint == old
        for name in ("private_off", "grant", "enable"):
            s.command(name)
        s.foreground_event()
        clock.advance(SECOND)
        s.foreground_event()
        s.close()
    assert [r[0] for r in pair(path)[1]] == [intervals[0][0], SECOND]


@pytest.mark.parametrize("committed", [False, True])
def test_lost_commit_ack_reads_persisted_pair(tmp_path, monkeypatch, committed):
    path = tmp_path / "uncertain.db"
    connect = sqlite3.connect

    class Uncertain(sqlite3.Connection):
        armed = False

        def execute(self, sql, parameters=(), /):
            if self.armed and sql == "COMMIT":
                if committed:
                    super().execute(sql)
                raise sqlite3.OperationalError("synthetic acknowledgement failure")
            return super().execute(sql, parameters)

    monkeypatch.setattr(
        sqlite3, "connect", lambda *a, **kw: connect(*a, factory=Uncertain, **kw)
    )
    with DatabaseWriter(path) as writer:
        clock = FakeClock()
        session = IntervalSession(writer, clock, SyntheticAdapter())
        session.command("grant")
        session.command("enable")
        for delta in (0, 5, 5):
            clock.advance(delta * SECOND)
            session.tick()
        writer._owned_connection().armed = True
        if committed:
            session.flush()
            session.flush()
        else:
            with pytest.raises(StorageError, match="not confirmed"):
                session.flush()
            assert session.gate.begin() is None
        session.close()
    (seq, observed), intervals = pair(path)
    assert seq == (3 if committed else 2)
    assert intervals == [((10 if committed else 5) * SECOND, observed)]


def test_interval_error_rolls_back_checkpoint_and_stops_collection(tmp_path):
    path = tmp_path / "error.db"
    with DatabaseWriter(path) as writer:
        clock = FakeClock()
        session = IntervalSession(writer, clock, SyntheticAdapter())
        session.command("grant")
        session.command("enable")
        for delta in (0, 5, 5):
            clock.advance(delta * SECOND)
            session.tick()
        before = pair(path)
        writer._owned_connection().execute("""
            CREATE TEMP TRIGGER fail_extension BEFORE UPDATE ON activity_intervals
            BEGIN SELECT RAISE(ABORT,'synthetic'); END
        """)
        with pytest.raises(StorageError, match="SQLite write failed"):
            session.flush()
        assert pair(path) == before and not session.collector.sample()
        session.close()


def test_restart_earlier_wall_clock_waits_for_saved_floor(tmp_path):
    path = tmp_path / "restart.db"
    for times in ((0, 5, 10), (0, 5, 10, 15)):
        clock = FakeClock()
        with DatabaseWriter(path) as writer:
            s = IntervalSession(writer, clock, SyntheticAdapter())
            s.command("grant")
            s.command("enable")
            for t in times:
                clock.advance(t * SECOND - clock.monotonic)
                s.tick()
            s.close()
    assert [row[0] for row in pair(path)[1]] == [10 * SECOND, 5 * SECOND]


def test_writer_rejects_overlapping_segments_as_one_batch(tmp_path):
    path = tmp_path / "overlap.db"
    with DatabaseWriter(path) as writer:
        run = writer.begin_run()
        start = FakeClock().utc
        end = start + timedelta(seconds=5)
        first = Interval(
            1, "a", start, end, 5 * SECOND, Origin.AUTOMATIC, BoundarySource.POLL
        )
        second = Interval(
            2,
            "b",
            start + timedelta(seconds=4),
            end,
            SECOND,
            Origin.AUTOMATIC,
            BoundarySource.EVENT,
        )
        with pytest.raises(StorageError, match="Overlapping"):
            writer.save_checkpoint(Checkpoint(run.run_id, 3, end, end), (first, second))
        assert writer.read_state().checkpoint is None and not pair(path)[1]
