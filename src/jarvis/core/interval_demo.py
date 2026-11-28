import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from jarvis.core.intervals import IntervalSession
from jarvis.storage.writer import DatabaseWriter
from jarvis.tracking.capture import SECOND, FakeClock
from jarvis.tracking.collector import SyntheticAdapter


def run(consent: bool, enable: bool) -> int:
    """Replay captured seconds 0, 5, 22, 27 on a new temporary profile."""
    print("Синтетический источник, временная БД. Моменты захвата: 0, 5, 22, 27 с.")
    with TemporaryDirectory(prefix="jarvis-interval-") as directory:
        path = Path(directory) / "demo.sqlite3"
        clock = FakeClock()
        with DatabaseWriter(path) as writer:
            session = IntervalSession(writer, clock, SyntheticAdapter())
            try:
                if consent:
                    session.command("grant")
                if enable:
                    session.command("enable")
                for delta in (0, 5, 17, 5):
                    clock.advance(delta * SECOND)
                    session.tick()
            finally:
                session.close()
        with closing(sqlite3.connect(path)) as reader:
            rows = reader.execute(
                """SELECT duration_us, origin, boundary_source FROM activity_intervals
                   ORDER BY start_sequence"""
            ).fetchall()
        print(f"Сохранено интервалов: {len(rows)}")
        for duration, origin, source in rows:
            print(f"{duration / SECOND:g} s  {origin}  {source}")
    return 0
