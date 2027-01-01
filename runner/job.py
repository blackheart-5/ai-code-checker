"""Run one version of a project in the sandbox."""
import base64
import io
import json
import os
import tarfile
import time
import uuid
from pathlib import Path

import yaml

from proxy.decoys import make_credentials
from runner.events import get_events
from runner.kube import kubectl

JOB_FILE = Path(__file__).parents[1] / "k8s" / "check-job.yaml"
SKIP = {".git", ".venv", "__pycache__"}
MAX_BYTES = 1_000_000
TIME_LIMIT = 300
MAX_FAILURES = 5      # failed status requests in a row


class RepoTooLarge(Exception):
    pass


def pack(repo):
    """Compress a folder into a .tar.gz in memory, inside one top folder like GitHub does."""
    def keep(item):
        return None if Path(item.name).name in SKIP else item

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(repo, arcname="repo", filter=keep)
    return buffer.getvalue()


def decoy_key():
    """The key shared with the proxy, so it can recognise our decoys."""
    if "DECOY_KEY" in os.environ:
        return os.environ["DECOY_KEY"].encode()
    encoded = kubectl("get", "secret", "decoy-key", "-o", "jsonpath={.data.key}", namespace="proxy")
    return base64.b64decode(encoded)


def start(name, archive, time_limit):
    """Send the code to the cluster, then start the job."""
    if len(archive) > MAX_BYTES:
        raise RepoTooLarge(f"The project is {len(archive):,} bytes compressed. The limit is {MAX_BYTES:,}.")
    access_key, secret_key = make_credentials(decoy_key())
    credentials = (f"[default]\naws_access_key_id = {access_key}\n"
                   f"aws_secret_access_key = {secret_key}\n")
    kubectl("create", "-f", "-", stdin=json.dumps({
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "labels": {"app": "check"}},
        "data": {"credentials": credentials},
        "binaryData": {"repo.tar.gz": base64.b64encode(archive).decode()},
    }))
    job = yaml.safe_load(JOB_FILE.read_text())
    job["metadata"]["name"] = name
    pod = job["spec"]["template"]["spec"]
    pod["activeDeadlineSeconds"] = time_limit
    for volume in pod["volumes"]:
        if volume["name"] == "repo":
            volume["configMap"]["name"] = name
    created = json.loads(kubectl("create", "-f", "-", "-o", "json", stdin=json.dumps(job)))
    # make the job own the code, so Kubernetes deletes both even if this program is killed
    owner = {"apiVersion": "batch/v1", "kind": "Job", "name": name, "uid": created["metadata"]["uid"]}
    kubectl("patch", "configmap", name, "--type=merge",
            "-p", json.dumps({"metadata": {"ownerReferences": [owner]}}))


def wait_for_pod(name, timeout):
    """Wait until the job's pod finishes, then return its details."""
    deadline = time.monotonic() + timeout
    failures = 0
    while time.monotonic() < deadline:
        try:
            pods = json.loads(kubectl("get", "pods", "-l", f"job-name={name}", "-o", "json"))
            failures = 0
        except RuntimeError:
            # one slow answer from the cluster must not throw away the whole check
            failures += 1
            if failures == MAX_FAILURES:
                raise
            time.sleep(2)
            continue
        for pod in pods["items"]:
            if pod["status"]["phase"] in ("Succeeded", "Failed"):
                return pod
        time.sleep(1)
    raise TimeoutError(f"{name} did not finish in {timeout} seconds")


def get_stages(pod):
    """Return each stage's exit code, or None if it never finished."""
    status = pod["status"]
    stages = {}
    for container in status.get("initContainerStatuses", []) + status.get("containerStatuses", []):
        finished = container["state"].get("terminated")
        stages[container["name"]] = finished["exitCode"] if finished else None
    return stages


def limits_hit(pod):
    """Return an event for each limit the pod ran into."""
    status = pod["status"]
    hit = []
    if status.get("reason") == "DeadlineExceeded":
        hit.append({"stage": None, "type": "limit", "target": "time limit"})
    for container in status.get("initContainerStatuses", []) + status.get("containerStatuses", []):
        if (container["state"].get("terminated") or {}).get("reason") == "OOMKilled":
            hit.append({"stage": container["name"], "type": "limit", "target": "memory limit"})
    return hit


def check(archive, time_limit=TIME_LIMIT, show_logs=False):
    """Run a packed project and return its stages and events."""
    name = f"check-{uuid.uuid4().hex[:8]}"
    try:
        start(name, archive, time_limit)
        pod = wait_for_pod(name, time_limit + 120)
        stages = get_stages(pod)
        if show_logs:
            for stage, code in stages.items():
                if code is not None:
                    print(f"--- {stage} (exit code {code})")
                    print(kubectl("logs", pod["metadata"]["name"], "-c", stage))
        return {"run": name, "stages": stages, "events": get_events(pod) + limits_hit(pod)}
    finally:
        # runs even if something above crashes
        kubectl("delete", "job,configmap", name, "--ignore-not-found")
