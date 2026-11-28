import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import current_thread
from typing import Self
from uuid import uuid4

from jarvis.storage.migrations import apply_migrations
from jarvis.storage.runtime_state import Checkpoint, RunStart, RuntimeState, as_utc
from jarvis.tracking.intervals import Interval
from jarvis.tracking.privacy import Policy, application_id


class StorageError(RuntimeError):
    def __init__(self, message: str, sqlite_error: sqlite3.Error | None = None):
        super().__init__(message)
        self.sqlite_error_code = getattr(sqlite_error, "sqlite_errorcode", None)


class CommitOutcomeUnknown(StorageError):
    """The caller must reopen the database and read the saved state."""


class StaleWriteError(StorageError):
    """The write targets an inactive run or an already-seen observation."""


class DatabaseWriter:
    """The only component that writes to SQLite. Use it from its owning thread."""

    def __init__(self, path: Path, *, busy_timeout_ms: int = 1000) -> None:
        self._owner = current_thread()
        self._connection: sqlite3.Connection | None = None
        if type(busy_timeout_ms) is not int or not 0 <= busy_timeout_ms <= 2**31 - 1:
            raise ValueError("Invalid SQLite busy timeout")
        self._path = path.resolve()
        self._timeout_ms = busy_timeout_ms
        self.reopen()

    def reopen(self) -> None:
        self._check_owner()
        if self._connection is not None:
            raise StorageError("Writer is already open")
        try:
            connection = sqlite3.connect(
                self._path, autocommit=True, timeout=self._timeout_ms / 1000
            )
            self._connection = connection
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA synchronous = FULL")
            # Check compatibility under the migration lock before changing journal mode.
            with self._transaction():
                apply_migrations(connection)
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if mode != "wal":
                raise StorageError("SQLite did not enable WAL")
            if connection.execute("PRAGMA synchronous").fetchone()[0] != 2:
                raise StorageError("SQLite did not enable synchronous=FULL")
        except sqlite3.Error as error:
            self.close()
            raise StorageError("Could not open or configure SQLite", error) from None
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._check_owner()
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def read_state(self) -> RuntimeState | None:
        connection = self._owned_connection()
        try:
            row = connection.execute(
                """
                SELECT run_id, clean_exit, checkpoint_run_id, checkpoint_sequence,
                       observed_at_utc, checkpoint_at_utc
                FROM runtime_state WHERE singleton = 1
                """
            ).fetchone()
        except sqlite3.Error as error:
            raise StorageError("Could not read SQLite runtime state", error) from None
        if row is None:
            return None
        run_id, clean_exit, checkpoint_run, sequence, observed_at, saved_at = row
        checkpoint = None
        if checkpoint_run is not None:
            try:
                checkpoint = Checkpoint(
                    checkpoint_run,
                    sequence,
                    as_utc(datetime.fromisoformat(observed_at)),
                    as_utc(datetime.fromisoformat(saved_at)),
                )
            except ValueError:
                raise StorageError("Invalid SQLite checkpoint timestamp") from None
        return RuntimeState(run_id, bool(clean_exit), checkpoint)

    def open_privacy(self, token: str) -> tuple[Policy, bool]:
        """Arm the durable guard before any stored grant can be used."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT consent, private, titles, exclusions, guard_token "
                "FROM privacy_settings WHERE singleton = 1"
            ).fetchone()
            if row is None or any(value not in (0, 1) for value in row[:3]):
                raise StorageError("Invalid privacy settings")
            try:
                rules = json.loads(row[3])
                if not isinstance(rules, list) or any(
                    application_id(r) != r for r in rules
                ):
                    raise ValueError
            except ValueError, TypeError, RecursionError:
                raise StorageError("Invalid privacy exclusions") from None
            recovered = row[4] is not None
            policy = Policy(
                bool(row[0]) and not recovered,
                bool(row[1]) or recovered,
                bool(row[2]) and not recovered,
                frozenset(rules),
            )
            connection.execute(
                "UPDATE privacy_settings SET consent=?, private=?, titles=?, guard_token=? "
                "WHERE singleton=1",
                (policy.consent, policy.private, policy.titles, token),
            )
        return policy, recovered

    def save_privacy(self, token: str, policy: Policy) -> None:
        with self._transaction() as connection:
            updated = connection.execute(
                "UPDATE privacy_settings SET consent=?, private=?, titles=?, exclusions=? "
                "WHERE singleton=1 AND guard_token=?",
                (
                    policy.consent,
                    policy.private,
                    policy.titles,
                    json.dumps(sorted(policy.exclusions)),
                    token,
                ),
            )
            if updated.rowcount != 1:
                raise StaleWriteError("Privacy settings ownership changed")

    def finish_privacy(self, token: str) -> None:
        with self._transaction() as connection:
            updated = connection.execute(
                "UPDATE privacy_settings SET guard_token=NULL WHERE singleton=1 AND guard_token=?",
                (token,),
            )
            if updated.rowcount != 1:
                raise StaleWriteError("Privacy settings ownership changed")

    def begin_run(self) -> RunStart:
        run_id = uuid4().hex
        with self._transaction() as connection:
            previous = self.read_state()
            connection.execute(
                """
                INSERT INTO runtime_state (singleton, run_id, clean_exit) VALUES (1, ?, 0)
                ON CONFLICT(singleton) DO UPDATE SET run_id = excluded.run_id, clean_exit = 0
                """,
                (run_id,),
            )
        return RunStart(run_id, previous)

    def save_checkpoint(
        self, checkpoint: Checkpoint, intervals: tuple[Interval, ...] = ()
    ) -> None:
        # The caller assigns the sequence when observing the event, before dispatch.
        if type(checkpoint.sequence) is not int or not 0 <= checkpoint.sequence < 2**63:
            raise ValueError("Invalid checkpoint sequence")
        observed_at = as_utc(checkpoint.observed_at).isoformat(timespec="microseconds")
        saved_at = as_utc(checkpoint.saved_at).isoformat(timespec="microseconds")
        with self._transaction() as connection:
            updated = connection.execute(
                """
                UPDATE runtime_state SET checkpoint_run_id = ?, checkpoint_sequence = ?,
                    observed_at_utc = ?, checkpoint_at_utc = ?
                WHERE singleton = 1 AND run_id = ? AND clean_exit = 0
                AND (checkpoint_run_id IS NULL OR checkpoint_run_id <> run_id
                     OR checkpoint_sequence < ?)
                """,
                (
                    checkpoint.run_id,
                    checkpoint.sequence,
                    observed_at,
                    saved_at,
                    checkpoint.run_id,
                    checkpoint.sequence,
                ),
            )
            if updated.rowcount != 1:
                raise StaleWriteError("Checkpoint rejected for stale run or sequence")
            for interval in intervals:
                if (
                    interval.start_sequence >= checkpoint.sequence
                    or interval.end > checkpoint.observed_at
                ):
                    raise StorageError("Interval exceeds checkpoint")
                # In an ordered, disjoint history only the last start before end
                # can overlap. Exclude the row being extended by this batch.
                neighbour = connection.execute(
                    """SELECT end_utc FROM activity_intervals WHERE start_utc < ?
                       AND (run_id, start_sequence) <> (?, ?)
                       ORDER BY start_utc DESC LIMIT 1""",
                    (
                        as_utc(interval.end).isoformat(timespec="microseconds"),
                        checkpoint.run_id,
                        interval.start_sequence,
                    ),
                ).fetchone()
                if neighbour and neighbour[0] > as_utc(interval.start).isoformat(
                    timespec="microseconds"
                ):
                    raise StorageError("Overlapping foreground intervals")
                updated = connection.execute(
                    """
                    INSERT INTO activity_intervals
                    (run_id, start_sequence, app_id, start_utc, end_utc, duration_us,
                     origin, original_origin, boundary_source) VALUES (?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(run_id,start_sequence) DO UPDATE SET
                        end_utc=excluded.end_utc, duration_us=excluded.duration_us
                    WHERE app_id=excluded.app_id AND start_utc=excluded.start_utc
                      AND origin=excluded.origin AND boundary_source=excluded.boundary_source
                      AND end_utc<=excluded.end_utc AND duration_us<=excluded.duration_us
                    """,
                    (checkpoint.run_id, *self._interval_values(interval)),
                )
                if updated.rowcount != 1:
                    raise StaleWriteError("Conflicting interval extension")

    @staticmethod
    def _interval_values(interval: Interval) -> tuple:
        return (
            interval.start_sequence,
            interval.app_id,
            as_utc(interval.start).isoformat(timespec="microseconds"),
            as_utc(interval.end).isoformat(timespec="microseconds"),
            interval.duration_us,
            interval.origin,
            interval.origin,
            interval.boundary_source,
        )

    def batch_committed(
        self, checkpoint: Checkpoint, intervals: tuple[Interval, ...]
    ) -> bool:
        """Verify the actual pair on a reopened connection after a lost acknowledgement."""
        with self._transaction() as connection:
            state = self.read_state()
            if (
                state is None
                or state.run_id != checkpoint.run_id
                or state.checkpoint != checkpoint
            ):
                return False
            for interval in intervals:
                row = connection.execute(
                    """SELECT start_sequence, app_id, start_utc, end_utc, duration_us,
                              origin, original_origin, boundary_source FROM activity_intervals
                       WHERE run_id=? AND start_sequence=?""",
                    (checkpoint.run_id, interval.start_sequence),
                ).fetchone()
                if row != self._interval_values(interval):
                    raise StorageError("Stored interval does not match its checkpoint")
            return True

    def mark_clean_exit(self, run_id: str) -> None:
        with self._transaction() as connection:
            updated = connection.execute(
                "UPDATE runtime_state SET clean_exit = 1 WHERE singleton = 1 AND run_id = ?",
                (run_id,),
            )
            if updated.rowcount != 1:
                raise StaleWriteError("Clean exit rejected for stale run")

    def _check_owner(self) -> None:
        if current_thread() is not self._owner:
            raise StorageError("SQLite writer used outside its owning thread")

    def _owned_connection(self) -> sqlite3.Connection:
        self._check_owner()
        if self._connection is None:
            raise StorageError("SQLite writer is closed")
        return self._connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._owned_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as error:
            raise StorageError("Could not start SQLite transaction", error) from None
        try:
            yield connection
        except BaseException as error:
            self._rollback(connection)
            if isinstance(error, sqlite3.Error):
                raise StorageError("SQLite write failed", error) from None
            raise
        try:
            connection.execute("COMMIT")
        except sqlite3.Error as error:
            self._rollback(connection)
            self.close()
            raise CommitOutcomeUnknown(
                "SQLite commit outcome is unknown; reopen and read the saved state",
                error,
            ) from None

    def _rollback(self, connection: sqlite3.Connection) -> None:
        if connection.in_transaction:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                self.close()
