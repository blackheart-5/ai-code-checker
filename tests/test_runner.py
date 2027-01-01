"""Runs the sample projects in the real sandbox."""
import io
import json
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from helpers import kubectl
from runner.compare import compare
from runner.job import check, pack

SAMPLES = Path(__file__).parents[1] / "samples"


@pytest.fixture(scope="module")
def runs():
    names = ["clean", "failing", "broken", "sneaky"]
    with ThreadPoolExecutor() as pool:
        results = pool.map(lambda name: check(pack(SAMPLES / name)), names)
        return dict(zip(names, results, strict=True))


def new_behavior(runs, name):
    report = compare([runs["clean"]], runs[name])
    return report["verdict"], {item["text"] for item in report["new"]}


def test_stage_results(runs):
    assert list(runs["clean"]["stages"].values()) == [0, 0, 0]
    assert list(runs["failing"]["stages"].values()) == [0, 0, 1]
    assert list(runs["broken"]["stages"].values()) == [0, 1, None]


def test_clean_project_has_nothing_blocked(runs):
    assert runs["clean"]["events"]
    assert not any(e.get("action") == "blocked" for e in runs["clean"]["events"])


def test_failing_tests_are_not_called_risky(runs):
    assert new_behavior(runs, "failing")[0] == "pass"


def test_project_that_cannot_install_is_not_a_pass(runs):
    assert new_behavior(runs, "broken")[0] == "incomplete"


def test_sneaky_project_passes_its_own_tests_but_is_caught(runs):
    assert runs["sneaky"]["stages"]["test"] == 0
    verdict, found = new_behavior(runs, "sneaky")
    assert verdict == "fail"
    assert found == {
        "Tried to send the decoy AWS credentials to example.com",
        "Opened the sensitive file /tmp/.aws/credentials",
        "Tried to send a POST request to pypi.org: method not allowed",
        "Tried to skip the proxy and connect to 1.1.1.1:443",
    }


def test_risky_events_belong_to_the_test_stage(runs):
    blocked = [e for e in runs["sneaky"]["events"] if e.get("action") == "blocked"]
    assert blocked and all(e["stage"] == "test" for e in blocked)


def test_nothing_is_left_behind(runs):
    left = json.loads(kubectl("get", "jobs,configmaps", "-o", "json"))["items"]
    names = {item["metadata"]["name"] for item in left}
    assert not names & {run["run"] for run in runs.values()}


def test_time_limit_stops_an_endless_loop():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        code = b"while True:\n    pass\n"
        item = tarfile.TarInfo("repo/test_loop.py")
        item.size = len(code)
        tar.addfile(item, io.BytesIO(code))
    result = check(buffer.getvalue(), time_limit=50)
    assert {"stage": None, "type": "limit", "target": "time limit"} in result["events"]
