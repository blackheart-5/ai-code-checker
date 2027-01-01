"""Collect what a pod did, from two records it cannot edit."""
import json
from datetime import datetime

from runner.kube import kubectl

PROXY = "10.96.80.80:8080"
# our own check in k8s/check-job.yaml that the network is blocked, before any project code runs
OWN_CHECK = {("unpack", "connection", "1.1.1.1:443"), ("unpack", "connection", "10.96.0.1:443")}


class LostRecord(RuntimeError):
    """Part of the evidence is missing, so the check cannot be trusted."""


def stage_starts(pod, trace=()):
    """Return (start time, stage name) for each stage that ran, in order.

    Kubernetes gives only whole seconds, so use gVisor's exact time when we have it.
    """
    exact = {}
    for event in trace:
        if event["type"] == "start":
            exact.setdefault(event["target"], event["time"])
    status = pod["status"]
    starts = []
    for container in status.get("initContainerStatuses", []) + status.get("containerStatuses", []):
        state = container["state"].get("terminated") or container["state"].get("running")
        if state and state.get("startedAt"):
            container_id = container.get("containerID", "").removeprefix("containerd://")
            start = exact.get(container_id) or datetime.fromisoformat(state["startedAt"]).timestamp()
            starts.append((start, container["name"]))
    return starts


def find_stage(starts, moment):
    """Return the latest stage that had started at this moment."""
    stage = None
    for start, name in starts:
        if moment >= start:
            stage = name
    return stage


def proxy_ran_all_along(proxies, pod):
    """A restart empties the proxy's log, so code could crash it to hide what it sent."""
    began = datetime.fromisoformat(pod["status"]["startTime"])
    states = [c["state"] for proxy in proxies for c in proxy["status"].get("containerStatuses", [])]
    return bool(states) and all(
        "running" in state and datetime.fromisoformat(state["running"]["startedAt"]) < began for state in states)


def network_events(pod):
    """Requests that reached the proxy, from the proxy's own log."""
    log = kubectl("logs", "deployment/proxy",
                  f"--since-time={pod['status']['startTime']}", namespace="proxy")
    # look after reading the log, so a restart in between is noticed too
    proxies = json.loads(kubectl("get", "pods", "-l", "app=proxy", "-o", "json", namespace="proxy"))
    if not proxy_ran_all_along(proxies["items"], pod):
        raise LostRecord("The proxy restarted during the check, so its record is incomplete")
    entries = [json.loads(line) for line in log.splitlines() if line.startswith("{")]
    # skip requests that came from other pods
    return [e for e in entries if e["client"] == pod["status"].get("podIP")]


def trace_events(pod):
    """Files, direct connections and programs, from gVisor's log on the node."""
    tracers = json.loads(kubectl(
        "get", "pods", "-l", "app=tracer", "-o", "json",
        f"--field-selector=spec.nodeName={pod['spec']['nodeName']}", namespace="monitor"))
    tracer = tracers["items"][0]["metadata"]["name"]
    return json.loads(kubectl(
        "exec", tracer, "--", "python", "/app/read_trace.py",
        pod["metadata"]["uid"], PROXY, namespace="monitor"))


def get_events(pod):
    """Return everything the pod did, in order, labeled by stage."""
    trace = trace_events(pod)
    starts = stage_starts(pod, trace)
    seen = network_events(pod) + [e for e in trace if e["type"] != "start"]
    events = []
    for entry in sorted(seen, key=lambda e: e["time"]):
        event = {"stage": find_stage(starts, entry["time"])}
        for name in ("type", "method", "target", "path", "action", "reason", "decoy"):
            if entry.get(name) not in (None, False, ""):
                event[name] = entry[name]
        if (event["stage"], event["type"], event.get("target")) not in OWN_CHECK:
            events.append(event)
    return events
