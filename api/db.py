"""Everything we ask the database."""
import json
import os

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://checker:local-only@127.0.0.1:5433/checker")
MAX_ATTEMPTS = 3
# a worker that has been busy for longer than this has died.
# Keep it shorter than the queue's 15 minute visibility timeout.
LOST_AFTER = "14 minutes"


def query(sql, **values):
    """Run one statement and return its rows as dictionaries."""
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=5) as connection:
        result = connection.execute(sql, values)
        return result.fetchall() if result.description else []


def save_run(run):
    """Save a new run and return its id, or None if we already have it."""
    rows = query("""
        INSERT INTO runs (delivery_id, repo, pr_number, installation_id, base_sha, head_sha)
        VALUES (%(delivery_id)s, %(repo)s, %(pr_number)s, %(installation_id)s, %(base_sha)s, %(head_sha)s)
        ON CONFLICT DO NOTHING
        RETURNING id""", **run)
    return rows[0]["id"] if rows else None


def claim(run_id):
    """Mark a run as ours and return it, or None if there is nothing to do.

    It is one statement, so two workers can never both claim the same run.
    """
    rows = query("""
        UPDATE runs SET status = 'running', started_at = now(), attempts = attempts + 1
        WHERE id = %(id)s AND (status = 'queued'
              OR (status = 'running' AND started_at < now() - %(lost_after)s::interval))
        RETURNING *""", id=run_id, lost_after=LOST_AFTER)
    return rows[0] if rows else None


def save_report(run_id, report):
    query("UPDATE runs SET report = %(report)s WHERE id = %(id)s",
          id=run_id, report=json.dumps(report))


def clean(error):
    """Error text can include odd characters from untrusted code, which Postgres refuses."""
    return error and "".join(c if c.isprintable() else "?" for c in error)[:1000]


def finish(run_id, error=None):
    query("""UPDATE runs SET status = %(status)s, error = %(error)s, finished_at = now()
             WHERE id = %(id)s""",
          id=run_id, error=clean(error), status="error" if error else "done")


def try_again(run_id, error):
    """Put a failed run back in line."""
    query("UPDATE runs SET status = 'queued', queued_at = now(), error = %(error)s WHERE id = %(id)s",
          id=run_id, error=clean(error))


def is_latest(run):
    """False if the pull request has newer commits than this run."""
    return query("SELECT max(id) AS id FROM runs WHERE repo = %(repo)s AND pr_number = %(pr_number)s",
                 repo=run["repo"], pr_number=run["pr_number"])[0]["id"] == run["id"]


def waiting_too_long():
    """Return runs that were saved but may never have reached the queue."""
    return [row["id"] for row in query("""
        UPDATE runs SET queued_at = now()
        WHERE status = 'queued' AND queued_at < now() - interval '10 minutes'
        RETURNING id""")]


def give_up_on_lost_runs():
    """Close runs whose worker died on the last try."""
    return query("""
        UPDATE runs SET status = 'error', finished_at = now(), error = 'The worker stopped unexpectedly'
        WHERE status = 'running' AND attempts >= %(max_attempts)s
              AND started_at < now() - %(lost_after)s::interval
        RETURNING *""", max_attempts=MAX_ATTEMPTS, lost_after=LOST_AFTER)
