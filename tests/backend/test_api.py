import hashlib
import hmac
import json
import uuid

import pytest
from botocore.exceptions import EndpointConnectionError
from fastapi.testclient import TestClient

from api import db, jobs, main

client = TestClient(main.app)
pytestmark = pytest.mark.usefixtures("empty_database")


def send(action="opened", head=None, delivery=None, event="pull_request", secret=b"test-secret"):
    """Send the API a message, signed the way GitHub signs it."""
    body = json.dumps({
        "action": action,
        "repository": {"full_name": "test/repo"},
        "installation": {"id": 1},
        "pull_request": {
            "number": 7,
            "base": {"sha": "base"},
            "head": {"sha": head or uuid.uuid4().hex},
        },
    }).encode()
    return client.post("/webhooks/github", content=body, headers={
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery or uuid.uuid4().hex,
        "X-Hub-Signature-256": "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest(),
    })


def saved():
    return db.query("SELECT * FROM runs ORDER BY id")


def test_new_pull_request_is_saved_and_queued(queue):
    response = send(head="abc")
    assert response.status_code == 202
    [run] = saved()
    assert (run["repo"], run["pr_number"], run["head_sha"], run["status"]) == ("test/repo", 7, "abc", "queued")
    assert jobs.receive(wait=1)["Body"] == str(run["id"]) == str(response.json()["run_id"])


def test_wrong_secret_is_rejected(queue):
    assert send(secret=b"wrong").status_code == 401
    assert saved() == [] and queue() == (0, 0)


def test_missing_signature_is_rejected():
    assert client.post("/webhooks/github", content=b"{}").status_code == 401


def test_changed_body_is_rejected():
    signature = "sha256=" + hmac.new(b"test-secret", b"{}", hashlib.sha256).hexdigest()
    response = client.post("/webhooks/github", content=b"{ }", headers={"X-Hub-Signature-256": signature})
    assert response.status_code == 401


def test_huge_body_is_rejected():
    assert client.post("/webhooks/github", content=b"x" * (main.MAX_BODY + 1)).status_code == 413


def test_same_delivery_is_queued_once(queue):
    assert send(delivery="same").json()["result"] == "queued"
    assert send(delivery="same").json()["result"] == "duplicate"
    assert queue() == (1, 0)


def test_same_commits_are_queued_once(queue):
    assert send(head="same").json()["result"] == "queued"
    assert send(head="same").json()["result"] == "duplicate"
    assert queue() == (1, 0)


def test_other_events_are_ignored(queue):
    assert send(action="closed").json()["result"] == "ignored"
    assert send(event="push").json()["result"] == "ignored"
    assert saved() == [] and queue() == (0, 0)


def test_run_is_kept_when_the_queue_is_down(monkeypatch):
    def fail(run_id):
        raise EndpointConnectionError(endpoint_url="queue")
    monkeypatch.setattr(jobs, "send", fail)
    assert send().status_code == 202
    assert saved()[0]["status"] == "queued"
