"""Gives the backend tests their own database and queue, away from your real ones."""
import os
from pathlib import Path

import psycopg
import pytest

SCHEMA = Path(__file__).parents[2] / "api" / "schema.sql"
SERVER = "postgresql://checker:local-only@127.0.0.1:5433"

os.environ["WEBHOOK_SECRET"] = "test-secret"
os.environ["DATABASE_URL"] = f"{SERVER}/checker_test"

from api import db, jobs  # noqa: E402  (needs the settings above)
from fake_github import APP_ID, FakeGitHub  # noqa: E402
from worker import github as github_module  # noqa: E402


@pytest.fixture(scope="session")
def database():
    with psycopg.connect(f"{SERVER}/checker", autocommit=True) as connection:
        connection.execute("DROP DATABASE IF EXISTS checker_test WITH (FORCE)")
        connection.execute("CREATE DATABASE checker_test")
    db.query(SCHEMA.read_text())


@pytest.fixture
def empty_database(database):
    db.query("TRUNCATE runs")


@pytest.fixture
def queue(monkeypatch):
    """A new queue for each test. Returns a function that counts its messages."""
    url = jobs.sqs.create_queue(QueueName=f"test-{os.urandom(4).hex()}",
                                Attributes={"VisibilityTimeout": "900"})["QueueUrl"]
    monkeypatch.setattr(jobs, "QUEUE_URL", url)

    def count():
        names = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"]
        found = jobs.sqs.get_queue_attributes(QueueUrl=url, AttributeNames=names)["Attributes"]
        return tuple(int(found[name]) for name in names)

    yield count
    jobs.sqs.delete_queue(QueueUrl=url)


@pytest.fixture
def github(monkeypatch, tmp_path):
    fake = FakeGitHub()
    key_file = tmp_path / "key.pem"
    key_file.write_text(fake.private_key())
    monkeypatch.setenv("GITHUB_APP_ID", str(APP_ID))
    monkeypatch.setenv("GITHUB_PRIVATE_KEY_FILE", str(key_file))
    monkeypatch.setattr(github_module, "API", fake.url)
    yield fake
    fake.server.shutdown()
