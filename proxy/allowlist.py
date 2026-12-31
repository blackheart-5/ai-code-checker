import json
import time

from mitmproxy import http

ALLOWED_HOSTS = {"pypi.org", "files.pythonhosted.org"}
ALLOWED_METHODS = {"CONNECT", "GET", "HEAD"}

def log(flow, action):
    print(json.dumps({
        "time": time.time(),
        "type": "network",
        "method": flow.request.method,
        "target": flow.request.host,
        "host_header": flow.request.pretty_host,
        "port": flow.request.port,
        "action": action,
        "path": flow.request.path
    }), flush=True)


def check(flow):
    allowed = (
        flow.request.method in ALLOWED_METHODS and
        flow.request.host in ALLOWED_HOSTS
        and flow.request.pretty_host in ALLOWED_HOSTS
    )
    if allowed:
        log(flow, "allowed")
    else:
        log(flow, "blocked")
        flow.response = http.Response.make(403, b"Blocked by sandbox proxy\n")

def http_connect(flow): # a client asks to open an HTTPS connection
    check(flow)

def request(flow): # a request, after HTTPS is decrypted
    check(flow)