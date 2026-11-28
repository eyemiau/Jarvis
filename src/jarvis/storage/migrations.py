from importlib.resources import files
from sqlite3 import Connection

APPLICATION_ID = 0x4A525653
MIGRATIONS = (
    "0001_runtime_state.sql",
    "0002_privacy.sql",
    "0003_activity_intervals.sql",
)


class IncompatibleSchemaError(RuntimeError):
    """The database does not have a supported JARVIS schema."""


def apply_migrations(connection: Connection) -> None:
    """Run under the writer's transaction with explicit SQLite transaction control."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    application_id = connection.execute("PRAGMA application_id").fetchone()[0]

    if not 0 <= version <= len(MIGRATIONS):
        raise IncompatibleSchemaError(f"Unsupported SQLite schema version: {version}")
    if version == 0:
        has_objects = connection.execute(
            "SELECT 1 FROM sqlite_schema LIMIT 1"
        ).fetchone()
        if application_id != 0 or has_objects:
            raise IncompatibleSchemaError("Unrecognized unversioned SQLite database")
    elif application_id != APPLICATION_ID:
        raise IncompatibleSchemaError("SQLite database does not belong to JARVIS")

    for number, name in enumerate(MIGRATIONS[version:], start=version + 1):
        script = files("jarvis.storage").joinpath("migrations", name)
        connection.executescript(script.read_text(encoding="utf-8"))
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version = {number}")
