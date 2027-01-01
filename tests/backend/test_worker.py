"""Tests the worker with a real database and queue, but a fake GitHub and no sandbox."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from botocore.exceptions import EndpointConnectionError

from api import db, jobs, metrics
from fake_github import APP_ID
from runner.job import MAX_BYTES
from worker import process
from worker.github import MARKER

pytestmark = pytest.mark.usefixtures("empty_database")

STAGES = {"unpack": 0, "install": 0, "test": 0}
REPORT = {
    "verdict": "fail", "unchanged": 0, "base_stages": STAGES, "pr_stages": STAGES,
    # \x00 and \ud800 are characters that untrusted code could put in a file name
    "new": [{"severity": "high", "stage": "test", "text": "Opened the sensitive file /x\x00\ud800"}],
}


@pytest.fixture
def checks(monkeypatch, github):
    """Replace the sandbox. Returns the list of checks that were run."""
    github.commits = {"base": b"old code", "head": b"new code", "newer": b"newer code"}
    ran = []

    def fake_check(base, pr):
        ran.append((base, pr))
        return REPORT
    monkeypatch.setattr(process, "run_and_compare", fake_check)
    return ran


def new_run(head="head"):
    run_id = db.save_run({"delivery_id": head, "repo": "test/repo", "pr_number": 7,
                          "installation_id": 1, "base_sha": "base", "head_sha": head})
    jobs.send(run_id)
    return run_id


def get(run_id):
    return db.query("SELECT * FROM runs WHERE id = %(id)s", id=run_id)[0]


def work():
    process.handle(jobs.receive(wait=1))


def test_result_is_saved_and_commented(queue, github, checks):
    run_id = new_run()
    work()
    assert checks == [(b"old code", b"new code")]
    assert get(run_id)["status"] == "done"
    assert get(run_id)["report"] == REPORT
    [comment] = github.comments
    assert "Opened the sensitive file" in comment["body"] and "Checked commit head" in comment["body"]
    assert queue() == (0, 0)


def test_token_is_limited_to_one_repository(queue, github, checks):
    new_run()
    work()
    assert github.tokens == [{"repositories": ["repo"],
                              "permissions": {"contents": "read", "pull_requests": "write"}}]


def test_new_commits_update_the_same_comment(queue, github, checks):
    github.add_comment("Nice work!")
    github.add_comment(f"{MARKER} written by someone else")
    new_run()
    work()
    new_run("newer")
    work()
    assert len(github.comments) == 3
    assert github.comments[1]["body"] == f"{MARKER} written by someone else"
    assert "Checked commit newer" in github.comments[2]["body"]


def test_old_result_does_not_replace_a_newer_one(queue, github, checks):
    old = new_run()
    new_run("newer")
    work()
    assert get(old)["status"] == "done" and github.comments == []


def test_same_message_twice_is_checked_once(queue, github, checks):
    run_id = new_run()
    jobs.send(run_id)
    work()
    work()
    assert len(checks) == 1 and queue() == (0, 0)


def test_two_workers_cannot_claim_the_same_run(queue):
    run_id = new_run()
    with ThreadPoolExecutor(8) as pool:
        claims = list(pool.map(lambda _: db.claim(run_id), range(8)))
    assert sum(claim is not None for claim in claims) == 1


def test_failure_is_tried_again(queue, github, checks, monkeypatch):
    monkeypatch.setattr(process, "RETRY_AFTER", 0)
    github.broken = 1
    run_id = new_run()
    work()
    assert get(run_id)["status"] == "queued" and queue() == (1, 0)
    work()
    assert get(run_id)["status"] == "done" and get(run_id)["attempts"] == 2


def test_gives_up_after_three_tries_and_says_so(queue, github, checks, monkeypatch):
    def crash(base, pr):
        raise RuntimeError("cluster is down\x00\ud800")
    monkeypatch.setattr(process, "run_and_compare", crash)
    monkeypatch.setattr(process, "RETRY_AFTER", 0)
    run_id = new_run()
    for _ in range(3):
        work()
    assert get(run_id)["status"] == "error" and "cluster is down" in get(run_id)["error"]
    assert "This is not a pass" in github.comments[0]["body"]
    assert "cluster is down" not in github.comments[0]["body"]
    assert queue() == (1, 0)        # left for the dead-letter queue


def test_crash_after_saving_does_not_run_the_check_again(queue, github, checks):
    run_id = new_run()
    db.save_report(run_id, REPORT)
    work()
    assert checks == [] and len(github.comments) == 1 and get(run_id)["status"] == "done"


@pytest.mark.parametrize("commits, reason", [
    ({"base": b"old code"}, "Could not download commit head"),
    ({"base": b"old code", "head": b"x" * (MAX_BYTES + 1)}, "over the limit"),
])
def test_code_we_cannot_check_is_not_retried(queue, github, checks, commits, reason):
    github.commits = commits
    run_id = new_run()
    work()
    assert get(run_id)["status"] == "error" and queue() == (0, 0) and checks == []
    assert reason in github.comments[0]["body"]


def test_run_that_never_reached_the_queue_is_queued_again(queue):
    run_id = new_run()
    jobs.delete(jobs.receive(wait=1))
    process.tidy()
    assert queue() == (0, 0)        # too early
    db.query("UPDATE runs SET queued_at = now() - interval '11 minutes'")
    process.tidy()
    process.tidy()
    assert jobs.receive(wait=1)["Body"] == str(run_id) and queue() == (0, 1)


def test_another_worker_takes_over_after_a_crash(queue, github, checks):
    run_id = new_run()
    db.claim(run_id)                # this worker dies here
    assert db.claim(run_id) is None
    db.query("UPDATE runs SET started_at = now() - interval '15 minutes'")
    work()
    assert get(run_id)["status"] == "done"


def test_run_is_closed_when_the_worker_keeps_dying(queue, github, checks):
    run_id = new_run()
    db.query("UPDATE runs SET status = 'running', attempts = 3, started_at = now() - interval '15 minutes'")
    process.tidy()
    assert get(run_id)["status"] == "error"
    assert "This is not a pass" in github.comments[0]["body"]
    assert APP_ID == github.comments[0]["performed_via_github_app"]["id"]


def test_metrics_are_sent(queue, github, checks, monkeypatch):
    sent = []

    class CloudWatch:
        def put_metric_data(self, **request):
            sent.extend(metric["MetricName"] for metric in request["MetricData"])
    monkeypatch.setattr(metrics, "cloudwatch", CloudWatch())
    new_run()
    work()
    assert sent == ["QueueWait", "CheckTime", "Flagged"]


def test_broken_metrics_do_not_stop_a_check(queue, github, checks, monkeypatch):
    class CloudWatch:
        def put_metric_data(self, **request):
            raise EndpointConnectionError(endpoint_url="cloudwatch")
    monkeypatch.setattr(metrics, "cloudwatch", CloudWatch())
    run_id = new_run()
    work()
    assert get(run_id)["status"] == "done" and len(github.comments) == 1
