"""Collect what a pod did, from two records it cannot edit."""
import json
from datetime import datetime

from runner.kube import kubectl

PROXY = "10.96.80.80:8080"


def stage_starts(pod):
    """Return (start time, stage name) for each stage that ran, in order."""
    status = pod["status"]
    starts = []
    for container in status.get("initContainerStatuses", []) + status.get("containerStatuses", []):
        state = container["state"].get("terminated") or container["state"].get("running")
        if state and state.get("startedAt"):
            start = datetime.fromisoformat(state["startedAt"]).timestamp()
            starts.append((start, container["name"]))
    return starts


def find_stage(starts, moment):
    """Return the latest stage that had started at this moment."""
    stage = None
    for start, name in starts:
        if moment >= start:
            stage = name
    return stage


def network_events(pod):
    """Requests that reached the proxy, from the proxy's own log."""
    log = kubectl("logs", "deployment/proxy",
                  f"--since-time={pod['status']['startTime']}", namespace="proxy")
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
    starts = stage_starts(pod)
    events = []
    for entry in sorted(network_events(pod) + trace_events(pod), key=lambda e: e["time"]):
        event = {"stage": find_stage(starts, entry["time"])}
        for name in ("type", "method", "target", "path", "action", "reason", "decoy"):
            if entry.get(name) not in (None, False, ""):
                event[name] = entry[name]
        events.append(event)
    return events
