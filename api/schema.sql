CREATE TABLE IF NOT EXISTS runs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    delivery_id     text NOT NULL UNIQUE,
    repo            text NOT NULL,
    pr_number       integer NOT NULL,
    installation_id bigint NOT NULL,
    base_sha        text NOT NULL,
    head_sha        text NOT NULL,
    status          text NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'running', 'done', 'error')),
    attempts        integer NOT NULL DEFAULT 0,
    -- json, not jsonb: jsonb refuses some characters that untrusted code can put in a report
    report          json,
    error           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    queued_at       timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    -- check the same pair of commits only once
    UNIQUE (repo, pr_number, base_sha, head_sha)
);
