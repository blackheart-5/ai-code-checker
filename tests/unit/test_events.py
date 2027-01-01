import pytest

from runner import events
from runner.events import find_stage, proxy_ran_all_along, stage_starts


def container(name, container_id, started):
    return {"name": name, "containerID": f"containerd://{container_id}",
            "state": {"terminated": {"startedAt": started, "exitCode": 0}}}


# times from the first real pull request, where a command ran 0.2 seconds before
# the whole second that Kubernetes recorded as the start of its stage
POD = {"status": {
    "initContainerStatuses": [container("unpack", "aaa", "2027-01-01T00:19:17Z"),
                              container("install", "bbb", "2027-01-01T00:19:21Z")]}}
SLEEP_RAN = 1798762760.836048
TRACE = [{"time": 1798762757.21, "type": "start", "target": "aaa"},
         {"time": 1798762760.52, "type": "start", "target": "bbb"}]


def test_whole_seconds_give_the_wrong_stage():
    assert find_stage(stage_starts(POD), SLEEP_RAN) == "unpack"


def test_exact_times_give_the_right_stage():
    assert find_stage(stage_starts(POD, TRACE), SLEEP_RAN) == "install"


def test_first_start_wins():
    # a later copy of the message must not move the start of a stage
    later = [*TRACE, {"time": SLEEP_RAN + 5, "type": "start", "target": "bbb"}]
    assert find_stage(stage_starts(POD, later), SLEEP_RAN) == "install"


CHECK = {"status": {"startTime": "2027-01-01T00:19:00Z"}}


def proxy(state):
    return {"status": {"containerStatuses": [{"state": state}]}}


@pytest.mark.parametrize("proxies, complete", [
    ([proxy({"running": {"startedAt": "2026-12-31T10:00:00Z"}})], True),
    ([proxy({"running": {"startedAt": "2027-01-01T00:19:30Z"}})], False),       # restarted during the check
    ([proxy({"waiting": {"reason": "CrashLoopBackOff"}})], False),
    ([], False),
])
def test_proxy_restart_is_noticed(proxies, complete):
    assert proxy_ran_all_along(proxies, CHECK) is complete


def test_only_our_own_network_check_is_left_out(monkeypatch):
    own = {"time": SLEEP_RAN - 2, "type": "connection", "target": "1.1.1.1:443"}        # during unpack
    theirs = {"time": SLEEP_RAN + 2, "type": "connection", "target": "1.1.1.1:443"}     # during install
    monkeypatch.setattr(events, "trace_events", lambda pod: [*TRACE, own, theirs])
    monkeypatch.setattr(events, "network_events", lambda pod: [])
    assert events.get_events(POD) == [{"stage": "install", "type": "connection", "target": "1.1.1.1:443"}]
