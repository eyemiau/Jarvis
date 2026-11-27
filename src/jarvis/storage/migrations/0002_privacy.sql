CREATE TABLE privacy_settings (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    consent INTEGER NOT NULL CHECK (consent IN (0, 1)),
    private INTEGER NOT NULL CHECK (private IN (0, 1)),
    titles INTEGER NOT NULL CHECK (titles IN (0, 1)),
    exclusions TEXT NOT NULL,
    guard_token TEXT
) STRICT;
INSERT INTO privacy_settings VALUES (1, 0, 0, 0, '[]', NULL);
