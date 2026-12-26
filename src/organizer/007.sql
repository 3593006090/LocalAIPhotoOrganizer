CREATE TABLE project_info (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    project_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
