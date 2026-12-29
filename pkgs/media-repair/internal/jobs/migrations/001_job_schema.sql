-- Baseline shared by fresh databases and the last unversioned release.
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT,
    queue_id INTEGER,
    download_id TEXT,
    title TEXT,
    source_fingerprint TEXT,
    planning_fingerprint TEXT,
    stable_since DATETIME,
    tracked_download_state TEXT,
    evidence TEXT,
    findings TEXT,
    collection_error TEXT,
    collection_outcome TEXT,
    plan TEXT,
    plan_result TEXT,
    attempt_question TEXT,
    guidance TEXT,
    runtime_tolerance_ms INTEGER,
    selected_file_id TEXT,
    selected_release_id INTEGER,
    retry_at DATETIME,
    planning_attempts INTEGER,
    pending_action TEXT,
    removal_fingerprint TEXT,
    removal_blocklist NUMERIC NOT NULL DEFAULT false,
    automatic_cleanup NUMERIC NOT NULL DEFAULT false,
    removal_accepted NUMERIC,
    revision INTEGER,
    in_queue NUMERIC,
    state TEXT,
    reason TEXT,
    outcome TEXT,
    updated_at DATETIME
);

CREATE UNIQUE INDEX IF NOT EXISTS queue_identity ON jobs(service, queue_id, download_id);

CREATE TABLE IF NOT EXISTS attempts (
    job_id INTEGER,
    number INTEGER,
    state TEXT,
    plan TEXT,
    output_path TEXT,
    import_request TEXT,
    history_id_before INTEGER,
    command_id INTEGER,
    import_started_at DATETIME,
    import_terminal_at DATETIME,
    import_receipt TEXT,
    question TEXT,
    reason TEXT,
    outcome TEXT,
    started_at DATETIME,
    updated_at DATETIME,
    PRIMARY KEY (job_id, number)
);

CREATE TABLE IF NOT EXISTS planning_results (
    job_id INTEGER,
    fingerprint TEXT,
    revision INTEGER,
    complete NUMERIC,
    attempts INTEGER,
    retry_at DATETIME,
    reason TEXT,
    plan TEXT,
    plan_result TEXT,
    PRIMARY KEY (job_id, fingerprint, revision)
);
