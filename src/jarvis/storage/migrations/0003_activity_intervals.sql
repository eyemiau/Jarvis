CREATE TABLE activity_intervals (
    run_id TEXT NOT NULL,
    start_sequence INTEGER NOT NULL CHECK (start_sequence > 0),
    app_id TEXT NOT NULL CHECK (length(app_id) BETWEEN 1 AND 256),
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL CHECK (end_utc > start_utc),
    duration_us INTEGER NOT NULL CHECK (duration_us > 0),
    origin TEXT NOT NULL CHECK (origin IN ('automatic','reconstructed','edited','manual')),
    original_origin TEXT NOT NULL CHECK (original_origin IN ('automatic','reconstructed','manual')),
    boundary_source TEXT NOT NULL CHECK (boundary_source IN ('poll','event')),
    PRIMARY KEY (run_id, start_sequence)
) STRICT;

CREATE INDEX activity_interval_start ON activity_intervals(start_utc);

CREATE TRIGGER preserve_interval_origin BEFORE UPDATE OF original_origin ON activity_intervals
WHEN NEW.original_origin <> OLD.original_origin
BEGIN
    SELECT RAISE(ABORT, 'Original interval origin is immutable');
END;
