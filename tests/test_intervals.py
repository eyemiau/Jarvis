import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta, timezone

import pytest

from jarvis.core.intervals import IntervalSession
from jarvis.storage.writer import DatabaseWriter
from jarvis.tracking.capture import SECOND, BoundarySource, FakeClock, PollSchedule
from jarvis.tracking.collector import SyntheticAdapter
from jarvis.tracking.intervals import missed_polls


@pytest.fixture
def scene(tmp_path):
    clock = FakeClock()
    adapter = SyntheticAdapter()
    writer = DatabaseWriter(tmp_path / "history.db")
    session = IntervalSession(writer, clock, adapter)
    try:
        yield session, clock, adapter, writer
    finally:
        session.close()


def start(session):
    session.command("grant")
    session.command("enable")


def rows(tmp_path):
    with closing(sqlite3.connect(tmp_path / "history.db")) as db:
        return db.execute(
            """SELECT app_id,duration_us,origin,original_origin,boundary_source
               FROM activity_intervals ORDER BY start_utc"""
        ).fetchall()


@pytest.mark.parametrize(
    ("delta", "missed"),
    [
        (0, 0),
        (7 * SECOND - 1, 0),
        (7 * SECOND, 0),
        (7 * SECOND + 1, 1),
        (12 * SECOND, 1),
        (12 * SECOND + 1, 2),
        (17 * SECOND - 1, 2),
        (17 * SECOND, 2),
        (17 * SECOND + 1, None),
    ],
)
def test_freshness_at_capture_precision(scene, tmp_path, delta, missed):
    session, clock, _, _ = scene
    start(session)
    session.foreground_event()
    clock.advance(delta)
    session.foreground_event()
    session.flush()
    assert missed_polls(delta) == missed
    actual = rows(tmp_path)
    if not delta or missed is None:
        assert not actual
    else:
        origin = "reconstructed" if missed else "automatic"
        assert actual == [("demo.exe", delta, origin, origin, "event")]


def test_poll_deadlines_stay_on_original_grid():
    schedule = PollSchedule(2 * SECOND)
    for wake, next_due in [(2, 7), (9, 12), (14, 17), (32, 37)]:
        assert schedule.due(wake * SECOND)
        assert schedule.next_deadline == next_due * SECOND
        assert not schedule.due(wake * SECOND)


def test_segment_provenance_survives_reopen_and_may_be_audited(scene, tmp_path):
    session, clock, _, _ = scene
    start(session)
    for delta in (0, 5, 17, 5):
        clock.advance(delta * SECOND)
        session.tick()
    session.close()
    assert rows(tmp_path) == [
        ("demo.exe", 5 * SECOND, "automatic", "automatic", "poll"),
        ("demo.exe", 17 * SECOND, "reconstructed", "reconstructed", "poll"),
        ("demo.exe", 5 * SECOND, "automatic", "automatic", "poll"),
    ]
    # Simulate the future editor on a temporary database only.
    with closing(sqlite3.connect(tmp_path / "history.db", autocommit=True)) as db:
        db.execute(
            "UPDATE activity_intervals SET origin='edited' WHERE origin='reconstructed'"
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE activity_intervals SET original_origin='automatic' WHERE origin='edited'"
            )
    assert rows(tmp_path)[1][2:4] == ("edited", "reconstructed")


@pytest.mark.parametrize(
    ("source", "delta", "known"),
    [("event", 5, True), ("poll", 5, False), ("event", 8, False), ("poll", 17, False)],
)
def test_different_app_requires_known_transition(scene, tmp_path, source, delta, known):
    session, clock, adapter, _ = scene
    start(session)
    session.tick()
    clock.advance(delta * SECOND)
    adapter.switch("B.exe", "never stored")
    if source == "poll":
        session.tick()
    else:
        session.foreground_event()
    clock.advance(5 * SECOND)
    adapter.switch("demo.exe", "another title")
    session.foreground_event()
    expected = [("b.exe", 5 * SECOND, "automatic", "automatic", "event")]
    if known:
        expected.insert(
            0, ("demo.exe", delta * SECOND, "automatic", "automatic", "event")
        )
    assert rows(tmp_path) == expected


def test_unscheduled_delivery_preserves_capture_time_and_sequence(scene, tmp_path):
    session, clock, _, writer = scene
    start(session)
    staged = []
    for delta in (0, 5, 5, 5):
        clock.advance(delta * SECOND)
        assert session.collector.sample()
        assert session.gate.deliver(staged.append)
    assert [s.capture.sequence for s in staged] == [1, 2, 3, 4]
    clock.advance(100 * SECOND)
    foreign = replace(
        staged[3], capture=replace(staged[3].capture, run_id="other", sequence=100)
    )
    for event in (foreign, staged[0], staged[2], staged[1], staged[2], staged[3]):
        assert session.gate.publish(event)
        session.drain()
    session.flush()
    assert rows(tmp_path) == [
        ("demo.exe", 5 * SECOND, "automatic", "automatic", "poll")
    ]
    assert writer.read_state().checkpoint.observed_at == staged[-1].capture.utc


@pytest.mark.parametrize(
    "reason",
    [
        "loss",
        "overflow",
        "read_error",
        "lock",
        "sleep",
        "pause",
        "private",
        "revoke",
        "exclude",
    ],
)
def test_short_gap_is_never_bridged_after_loss_or_barrier(
    scene, tmp_path, reason, monkeypatch
):
    s, clock, adapter, _ = scene
    start(s)
    s.tick()
    clock.advance(5 * SECOND)
    s.tick()
    # A captured but not yet delivered observation must not cross the barrier.
    assert s.collector.sample()
    if reason == "loss":
        s.loss()
    elif reason == "overflow":
        for _ in range(31):
            assert s.collector.sample()
        assert not s.collector.sample()
    elif reason == "read_error":
        with monkeypatch.context() as patch:

            def error():
                raise OSError("synthetic")

            patch.setattr(adapter, "foreground", error)
            assert not s.collector.sample()
    elif reason in {"lock", "sleep"}:
        s.lifecycle(reason)
        assert not s.collector.sample()
        s.lifecycle("unlock" if reason == "lock" else "resume")
    elif reason == "pause":
        s.command("pause")
        s.command("enable")
    elif reason == "private":
        s.command("private_on")
        s.command("private_off")
        s.command("enable")
    elif reason == "revoke":
        s.command("revoke")
        s.command("grant")
        s.command("enable")
    else:
        s.command("exclude", " DEMO.EXE ")
        assert not s.collector.sample()
        s.command("include", "demo.exe")
    for _ in range(2):
        clock.advance(5 * SECOND)
        s.tick()
    assert [r[1] for r in rows(tmp_path)] == [5 * SECOND, 5 * SECOND]


def test_privacy_discards_uncommitted_detail_and_blocks_reads(scene, tmp_path):
    s, clock, adapter, writer = scene
    assert not s.collector.sample()
    s.command("grant")
    assert not s.collector.sample()
    s.command("enable")
    adapter.switch("allowed.exe", "forbidden-title-marker")
    s.tick()
    for _ in range(2):
        clock.advance(5 * SECOND)
        s.tick()
    committed = writer.read_state().checkpoint
    s.command("pause")
    clock.advance(20 * SECOND)
    s.checkpoint_timer()
    assert writer.read_state().checkpoint == committed
    assert [r[1] for r in rows(tmp_path)] == [5 * SECOND]
    s.command("exclude", "excluded.exe")
    s.command("enable")
    adapter.switch("EXCLUDED.EXE", "forbidden-title-marker")
    s.foreground_event()
    for filename in ("history.db", "history.db-wal"):
        data = (tmp_path / filename).read_bytes()
        for marker in (b"forbidden-title-marker", b"EXCLUDED.EXE"):
            assert marker not in data


def test_timer_updates_only_latest_capture_and_merges_same_segment(scene, tmp_path):
    s, clock, _, writer = scene
    start(s)
    for delta in (0, 5, 5):
        clock.advance(delta * SECOND)
        s.tick()
    latest = clock.utc
    before = writer.read_state().checkpoint
    clock.advance(15 * SECOND)
    s.checkpoint_timer()
    after = writer.read_state().checkpoint
    assert before.sequence == 2 and after.sequence == 3 and after.observed_at == latest
    for _ in range(3):
        clock.advance(17 * SECOND)
        s.checkpoint_timer()
        assert writer.read_state().checkpoint == after
    assert [r[1] for r in rows(tmp_path)] == [10 * SECOND]


def test_clock_jumps_and_timezone_never_invent_duration(scene, tmp_path):
    s, clock, _, _ = scene
    start(s)
    s.tick()
    clock.advance(5 * SECOND)
    clock.utc = clock.utc.astimezone(timezone(timedelta(hours=8)))
    s.tick()
    clock.advance(5 * SECOND)
    clock.utc -= timedelta(seconds=20)
    s.tick()
    clock.advance(5 * SECOND)
    clock.utc += timedelta(hours=1)
    s.tick()
    clock.advance(5 * SECOND)
    s.tick()
    clock.advance(5 * SECOND)
    clock.utc += timedelta(hours=1)
    s.tick()
    assert [r[1] for r in rows(tmp_path)] == [5 * SECOND, 5 * SECOND]


def test_delayed_lifecycle_cannot_unlock_newer_lock_or_cross_runs(scene):
    s, clock, _, _ = scene
    start(s)
    delayed = s.captures.take(BoundarySource.EVENT)
    clock.advance(SECOND)
    s.lifecycle("lock")
    s.lifecycle("unlock", delayed)
    s.lifecycle("unlock", replace(delayed, run_id="previous", sequence=100))
    assert not s.collector.sample()
    s.lifecycle("sleep")
    s.lifecycle("unlock")
    assert not s.collector.sample()
    s.lifecycle("resume")
    assert s.collector.sample()
