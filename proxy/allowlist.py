"""mitmproxy addon: the sandbox's only way out."""
import json
import os
import time

from decoys import contains_decoy
from mitmproxy import http

ALLOWED_HOSTS = {"pypi.org", "files.pythonhosted.org"}
ALLOWED_METHODS = {"GET", "HEAD"}
MAX_SENT = 5_000_000    # bytes
DECOY_KEY = os.environ["DECOY_KEY"].encode()


def log(flow, reason, decoy=False):
    print(json.dumps({
        "time": time.time(),
        # the pod's IP address keeps checks that run at once from mixing up their events
        "client": flow.client_conn.peername[0],
        "type": "network",
        "method": flow.request.method,
        "target": flow.request.host,
        "host_header": flow.request.pretty_host,
        "port": flow.request.port,
        "path": flow.request.path[:200],
        "action": "blocked" if reason else "allowed",
        "reason": reason,
        "decoy": decoy,
    }), flush=True)


def host_problem(flow):
    if (flow.request.host not in ALLOWED_HOSTS
            or flow.request.pretty_host not in ALLOWED_HOSTS):
        return "site not approved"
    return None


def everything_sent(flow):
    headers = b"\n".join(value for _, value in flow.request.headers.fields)
    return b"\n".join([flow.request.url.encode(), headers, flow.request.raw_content or b""])


def http_connect(flow):
    """The code asks to open an HTTPS connection.

    Even for a blocked site we let the code talk to the proxy, so we can see what
    it tries to send. The proxy never connects to a blocked site: see
    connection_strategy=lazy and upstream_cert=false in k8s/proxy.yaml.
    """
    log(flow, host_problem(flow))


def requestheaders(flow):
    """Stop a huge upload early, because the proxy keeps what it checks in memory."""
    size = flow.request.headers.get("content-length", "0")
    if not size.isdigit() or int(size) > MAX_SENT:
        log(flow, "sends too much data")
        flow.kill()


def responseheaders(flow):
    """Pass downloads on piece by piece, so big packages do not fill the memory."""
    if not host_problem(flow):
        flow.response.stream = True


def request(flow):
    """The decrypted request. Nothing has been sent to the real site yet."""
    decoy = contains_decoy(DECOY_KEY, everything_sent(flow))
    reason = host_problem(flow)
    if not reason and flow.request.method not in ALLOWED_METHODS:
        reason = "method not allowed"
    if not reason and flow.request.raw_content:
        reason = "request has a body"
    if not reason and decoy:
        reason = "contains decoy credentials"
    log(flow, reason, decoy)
    if reason:
        flow.response = http.Response.make(403, b"Blocked by sandbox proxy\n")


def tcp_start(flow):
    """Anything that isn't HTTP is dropped."""
    flow.kill()
