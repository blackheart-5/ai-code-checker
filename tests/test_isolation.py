import json
import subprocess
from pathlib import Path

import pytest
import yaml

POD_FILE = Path(__file__).parents[1] / "k8s" / "sandbox-pod.yaml"

def kubectl(*args, stdin=None):
    result = subprocess.run(
        ["kubectl", "-n", "sandbox", *args],
        input=stdin, text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout

def run_probe(name, label):
    pod = yaml.safe_load(POD_FILE.read_text())
    pod["metadata"]["name"] = name
    pod["metadata"]["labels"] = {"app": label}
    kubectl("delete", "pod", name, "--ignore-not-found")
    kubectl("apply", "-f", "-", stdin=json.dumps(pod))
    try:
        kubectl("wait", "--for=jsonpath={.status.phase}=Succeeded",
                f"pod/{name}", "--timeout=120s")
        return json.loads(kubectl("logs", name))
    finally:
        kubectl("delete", "pod", name, "--ignore-not-found")

@pytest.fixture(scope="module")
def sandbox():
    return run_probe("probe-sandbox", "sandbox")

@pytest.fixture(scope = "module")
def control():
    return run_probe("probe-control", "control")

def test_network_works_without_policy(control):
    assert all(control["network"].values())
    
def test_network_is_blocked(sandbox):
    assert not any(sandbox["network"].values())
    
def test_runs_as_non_root(sandbox):
    assert (sandbox["uid"], sandbox["gid"]) == (1000,1000)

def test_uses_gvisor(sandbox):
    assert sandbox["gvisor"]

def test_root_unwritable(sandbox):
    assert not sandbox["root_writable"]

def test_no_kubernetes_token(sandbox):
    assert not sandbox["has_token"]

def test_proxy_pypi(sandbox):
    assert sandbox["proxy"]["pypi.org"] == 200

def test_proxy_example(sandbox):
    assert sandbox["proxy"]["example.com"] == 403
    