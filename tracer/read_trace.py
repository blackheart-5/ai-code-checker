"""Print what one pod did, using the log gVisor writes on the node.

Usage: python read_trace.py <pod uid> <proxy ip:port>

The log is written outside the sandbox, so the untrusted code cannot edit it.
"""
import json
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

LOGS = Path("/var/log/runsc")
KEEP_SECONDS = 3600
MAX_EVENTS = 5000

SENSITIVE = (".aws/credentials", ".ssh/", ".netrc", ".git-credentials",
             ".docker/config.json", ".kube/config", "/etc/shadow")

LINE = re.compile(r"^I(\d{4} \d\d:\d\d:\d\d\.\d+) .*?strace\.go:\d+\] \[.*?\] .*? E (\w+)\((.*)$")
OPEN = re.compile(r"^.*?, 0x[0-9a-f]+ (.*), O_")
CONNECT = re.compile(r"\{Family: AF_INET6?, Addr: ([^,]+), Port: (\d+)\}")
EXEC = re.compile(r"^0x[0-9a-f]+ (\S+), ")
# gVisor prepares a container's folders just before it starts the container's code
START = re.compile(r'^I(\d{4} \d\d:\d\d:\d\d\.\d+) +\d+ vfs\.go:\d+\] Mounted "[^"]*/k8s\.io/([0-9a-f]{64})/')


def find_log(uid):
    for path in LOGS.glob("*/runsc.log.*.boot.txt"):
        with path.open(errors="replace") as file:
            # these lines are written before any code in the pod starts
            head = [file.readline() for _ in range(3)]
        if any(f"_{uid}/" in line for line in head):
            return path
    return None


def to_time(year, when):
    moment = datetime.strptime(f"{year}{when}", "%Y%m%d %H:%M:%S.%f")
    return moment.replace(tzinfo=timezone.utc).timestamp()


def parse(line, year, proxy):
    if match := START.match(line):
        return {"time": to_time(year, match[1]), "type": "start", "target": match[2]}
    match = LINE.match(line)
    if not match:
        return None
    when, call, args = match.groups()
    event = {"time": to_time(year, when)}
    if call == "openat" and (found := OPEN.match(args)):
        name = next((s for s in SENSITIVE if s in found[1]), None)
        if name:
            return event | {"type": "file", "target": found[1][:200]}
    if call == "connect" and (found := CONNECT.search(args)):
        address, port = found.groups()
        local = address.startswith("127.") or address == "::1"
        if not local and port != "0" and f"{address}:{port}" != proxy:
            return event | {"type": "connection", "target": f"{address}:{port}"}
    if call == "execve" and (found := EXEC.match(args)):
        return event | {"type": "process", "target": found[1].rsplit("/", 1)[-1][:200]}
    return None


def read(path, proxy):
    year = re.search(r"runsc\.log\.(\d{4})", path.name)[1]
    seen, events = set(), []
    with path.open(errors="replace") as file:
        for line in file:
            event = parse(line, year, proxy)
            if not event:
                continue
            key = (event["type"], event["target"], int(event["time"]))
            if key not in seen:
                seen.add(key)
                events.append(event)
            if len(events) >= MAX_EVENTS:
                # say so, or code could hide behind thousands of harmless events
                events.append({"time": event["time"], "type": "limit", "target": "activity record limit"})
                break
    return events


def delete_old_logs():
    for folder in LOGS.iterdir():
        if folder.is_dir() and time.time() - folder.stat().st_mtime > KEEP_SECONDS:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    log = find_log(sys.argv[1])
    if log is None:
        sys.exit("no gVisor log found for this pod")
    print(json.dumps(read(log, sys.argv[2])))
    delete_old_logs()
