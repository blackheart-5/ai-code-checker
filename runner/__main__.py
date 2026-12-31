import argparse
import base64
import io
import json
import sys
import tarfile
import time
import uuid
from pathlib import Path

import yaml

from runner.kube import kubectl

JOB_FILE = Path(__file__).parents[1] / "k8s" / "check-job.yaml"
SKIP = {".git", ".venv", "__pycache__"}
MAX_BYTES = 1_000_000


def pack(repo):
    """Compress the repo folder into a .tar.gz in memory."""
    def keep(item):
        return None if Path(item.name).name in SKIP else item

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(repo, arcname=".", filter=keep)
    data = buffer.getvalue()
    if len(data) > MAX_BYTES:
        raise SystemExit("Repo is too large for a ConfigMap")
    return data


def start(name, repo):
    """Send the code to the cluster, then start the job."""
    kubectl("create", "-f", "-", stdin=json.dumps({
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name},
        "binaryData": {"repo.tar.gz": base64.b64encode(pack(repo)).decode()},
    }))
    job = yaml.safe_load(JOB_FILE.read_text())
    job["metadata"]["name"] = name
    for volume in job["spec"]["template"]["spec"]["volumes"]:
        if volume["name"] == "repo":
            volume["configMap"]["name"] = name
    kubectl("create", "-f", "-", stdin=json.dumps(job))


def wait_for_pod(name, timeout=360):
    """Wait until the job's pod finishes, then return its details."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pods = json.loads(kubectl("get", "pods", "-l", f"job-name={name}", "-o", "json"))
        for pod in pods["items"]:
            if pod["status"]["phase"] in ("Succeeded", "Failed"):
                return pod
        time.sleep(2)
    raise TimeoutError(f"{name} did not finish in {timeout} seconds")


def get_stages(pod):
    """Return each stage's exit code, or None if it never ran."""
    status = pod["status"]
    stages = {}
    for container in status["initContainerStatuses"] + status["containerStatuses"]:
        finished = container["state"].get("terminated")
        # save finished["exitCode"] under the container's name,
        if finished:
            stages[container["name"]] = finished["exitCode"]
        if not finished:
            stages[container["name"]] = None
        #         or None if finished is empty
    return stages


def check(repo):
    name = f"check-{uuid.uuid4().hex[:8]}"
    try:
        start(name, repo)
        pod = wait_for_pod(name)
        stages = get_stages(pod)
        for stage, code in stages.items():
            if code is not None:
                print(f"--- {stage} (exit code {code})")
                print(kubectl("logs", pod["metadata"]["name"], "-c", stage))
        return {"run": name, "stages": stages}
    finally:
        # delete "job,configmap" called name, using --ignore-not-found
        kubectl("delete", "job,configmap", name,"--ignore-not-found")


parser = argparse.ArgumentParser(prog="runner")
parser.add_argument("command", choices=["check"])
parser.add_argument("repo", type=Path)
args = parser.parse_args()
sys.stdout.reconfigure(encoding="utf-8")

report = check(args.repo)
Path("report.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report, indent=2))