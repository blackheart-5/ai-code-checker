import json
from pathlib import Path

import pytest

from helpers import kubectl

POD_FILE = Path(__file__).parents[1] / "k8s" / "pip-test.yaml"


def proxy_events():
    lines = kubectl("logs", "deployment/proxy", namespace="proxy").splitlines()
    return [json.loads(line) for line in lines if line.startswith("{")]


@pytest.fixture(scope="module")
def pip_run():
    kubectl("delete", "pod", "pip-test", "--ignore-not-found")
    already_logged = len(proxy_events())
    kubectl("apply", "-f", str(POD_FILE))
    try:
        kubectl("wait", "--for=jsonpath={.status.phase}=Succeeded",
                "pod/pip-test", "--timeout=180s")
        output = kubectl("logs", "pip-test")
    finally:
        kubectl("delete", "pod", "pip-test", "--ignore-not-found")
    return {"output": output, "events": proxy_events()[already_logged:]}


def test_pip_install_works(pip_run):
    assert "installed requests" in pip_run["output"]


def test_package_download_is_logged(pip_run):
    assert any(e["target"] == "files.pythonhosted.org"
               and e["method"] == "GET"
               and e["action"] == "allowed"
               for e in pip_run["events"])


#test that a CONNECT to example.com was logged as blocked
def test_connect_example(pip_run):
    assert any(e["target"] == "example.com"
               and e["method"] == "CONNECT"
               and e["action"] == "blocked"
               for e in pip_run["events"])

# test that a POST to pypi.org was logged as blocked
def test_post_pypi(pip_run):
    assert any(e["target"] == "pypi.org"
               and e["method"] == "POST"
               and e["action"] == "blocked"
               for e in pip_run["events"])