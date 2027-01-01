import json

import pytest

from runner import job

DONE = json.dumps({"items": [{"status": {"phase": "Succeeded"}}]})


@pytest.fixture
def answers(monkeypatch):
    """Answer each kubectl call with the next item. Errors are raised."""
    queue = []

    def kubectl(*args, **options):
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(job, "kubectl", kubectl)
    monkeypatch.setattr(job.time, "sleep", lambda seconds: None)
    return queue


def test_short_cluster_problem_does_not_stop_a_check(answers):
    answers += [RuntimeError("TLS handshake timeout")] * 4 + [DONE]
    assert job.wait_for_pod("check-1", 60)["status"]["phase"] == "Succeeded"


def test_lasting_cluster_problem_is_reported(answers):
    answers += [RuntimeError("TLS handshake timeout")] * 5 + [DONE]
    with pytest.raises(RuntimeError, match="TLS handshake timeout"):
        job.wait_for_pod("check-1", 60)
