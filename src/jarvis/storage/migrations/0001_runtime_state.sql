CREATE TABLE runtime_state (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    run_id TEXT NOT NULL CHECK (length(run_id) > 0),
    clean_exit INTEGER NOT NULL CHECK (clean_exit IN (0, 1)),
    checkpoint_run_id TEXT CHECK (length(checkpoint_run_id) > 0),
    checkpoint_sequence INTEGER CHECK (checkpoint_sequence >= 0),
    observed_at_utc TEXT,
    checkpoint_at_utc TEXT,
    CHECK (
        (checkpoint_run_id IS NULL AND checkpoint_sequence IS NULL
            AND observed_at_utc IS NULL AND checkpoint_at_utc IS NULL)
        OR
        (checkpoint_run_id IS NOT NULL AND checkpoint_sequence IS NOT NULL
            AND observed_at_utc IS NOT NULL AND checkpoint_at_utc IS NOT NULL)
    )
) STRICT;
