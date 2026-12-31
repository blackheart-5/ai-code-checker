"""The whole path: signed message -> API -> queue -> worker -> sandbox -> comment.

Everything is real except GitHub.
"""
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from api import db, jobs
from runner.job import pack

ROOT = Path(__file__).parents[2]
BASE, HEAD = "a" * 40, "b" * 40


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.5)
    raise TimeoutError(f"Still waiting after {seconds} seconds")


@pytest.fixture
def services(empty_database, queue, github, tmp_path):
    """Start the real API and worker as separate programs."""
    port = free_port()
    settings = {**os.environ, "GITHUB_API_URL": github.url, "QUEUE_URL": jobs.QUEUE_URL,
                # the local queue, with made-up credentials
                "AWS_ENDPOINT_URL_SQS": "http://127.0.0.1:9324", "AWS_DEFAULT_REGION": "us-east-1",
                "AWS_ACCESS_KEY_ID": "local", "AWS_SECRET_ACCESS_KEY": "local"}
    commands = {"api": ["uvicorn", "api.main:app", "--port", str(port)], "worker": ["worker"]}
    running = []
    for name, command in commands.items():
        with open(tmp_path / f"{name}.log", "w") as log:
            running.append(subprocess.Popen([sys.executable, "-m", *command], cwd=ROOT,
                                            env=settings, stdout=log, stderr=log))
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        for process in running:
            process.terminate()
            process.wait()
        for name in commands:       # pytest shows this if the test fails
            print(f"--- {name}\n{(tmp_path / f'{name}.log').read_text()}")


def is_up(url):
    try:
        return httpx.get(f"{url}/healthz").status_code == 200
    except httpx.TransportError:
        return False


@pytest.mark.cluster
def test_sneaky_pull_request_gets_a_warning(services, github):
    github.commits = {BASE: pack(ROOT / "samples" / "clean"), HEAD: pack(ROOT / "samples" / "sneaky")}
    body = json.dumps({
        "action": "opened",
        "repository": {"full_name": "demo/shop"},
        "installation": {"id": 1},
        "pull_request": {"number": 7, "base": {"sha": BASE}, "head": {"sha": HEAD}},
    }).encode()
    wait_for(lambda: is_up(services), 20)

    response = httpx.post(f"{services}/webhooks/github", content=body, headers={
        "X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "demo-1",
        "X-Hub-Signature-256": "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()})
    print(response.status_code, response.json(), f"in {response.elapsed.total_seconds():.2f} seconds")
    assert response.status_code == 202
    assert response.elapsed.total_seconds() < 10        # GitHub stops waiting after this

    [run] = wait_for(lambda: db.query(
        "SELECT status, attempts, error, finished_at - created_at AS took FROM runs WHERE finished_at IS NOT NULL"), 240)
    print(run)
    assert run["status"] == "done" and run["attempts"] == 1
    [comment] = github.comments
    print(comment["body"])
    assert "**Needs review.**" in comment["body"]
    assert "Tried to send the decoy AWS credentials to example.com" in comment["body"]
