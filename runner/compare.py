"""Compare two runs and report only the behavior that is new."""
import re
from concurrent.futures import ThreadPoolExecutor

from runner.job import check

ORDER = ["critical", "high", "low", "info"]
FAILING = {"critical", "high"}
PACKAGE_SITES = {"pypi.org", "files.pythonhosted.org"}


def package_name(path):
    """Turn a PyPI address into a package name, or None."""
    parts = path.split("?")[0].strip("/").split("/")
    if len(parts) == 2 and parts[0] == "simple":
        name = parts[1]
    elif parts[0] == "packages" and len(parts) > 2:
        name = re.split(r"-\d", parts[-1])[0]
    else:
        return None
    return re.sub(r"[-_.]+", "-", name).lower()


def describe(event):
    """Return (severity, text) for an event, or None if it isn't worth showing."""
    kind, target = event["type"], event["target"]
    if event.get("decoy"):
        return "critical", f"Tried to send the decoy AWS credentials to {target}"
    if kind == "network" and event["action"] == "blocked":
        if event["method"] == "CONNECT":
            return "high", f"Tried to connect to {target}"
        return "high", f"Tried to send a {event['method']} request to {target}: {event['reason']}"
    if kind == "network":
        name = package_name(event.get("path", "")) if target in PACKAGE_SITES else None
        if name:
            return "info", f"Downloaded the package {name}"
        if event["method"] == "CONNECT":
            return None
        return "low", f"Requested {target}{event.get('path', '')}"
    if kind == "connection":
        return "high", f"Tried to skip the proxy and connect to {target}"
    if kind == "file":
        return "high", f"Opened the sensitive file {target}"
    if kind == "limit":
        return "high", f"Hit the {target}"
    if kind == "process":
        return "low", f"Started the program {target}"
    return None


def findings(events):
    """Return each different behavior once, as {(stage, text): severity}."""
    # a blocked CONNECT says nothing more once we have seen the request inside it
    seen_inside = {(e["stage"], e["target"]) for e in events
                   if e["type"] == "network" and e["method"] != "CONNECT"}
    found = {}
    for event in events:
        if (event["type"] == "network" and event["method"] == "CONNECT"
                and (event["stage"], event["target"]) in seen_inside):
            continue
        result = describe(event)
        if result:
            severity, text = result
            found[(event["stage"], text)] = severity
    return found


def compare(base_runs, pr_run):
    """Return a report with the behavior that is in the PR but in no base run."""
    known = {}
    for run in base_runs:
        known.update(findings(run["events"]))
    current = findings(pr_run["events"])
    new = [{"severity": severity, "stage": stage, "text": text}
           for (stage, text), severity in current.items() if (stage, text) not in known]
    new.sort(key=lambda f: ORDER.index(f["severity"]))
    if any(f["severity"] in FAILING for f in new):
        verdict = "fail"
    elif pr_run["stages"].get("test") is None:
        verdict = "incomplete"      # its tests never ran, so silence proves nothing
    else:
        verdict = "pass"
    return {
        "verdict": verdict,
        "new": new,
        "unchanged": len(current) - len(new),
        "base_stages": base_runs[0]["stages"],
        "pr_stages": pr_run["stages"],
        "base": base_runs,
        "pr": pr_run,
    }


def run_and_compare(base, pr, base_runs=1, **options):
    """Run both versions at the same time, then compare them."""
    with ThreadPoolExecutor() as pool:
        bases = [pool.submit(check, base, **options) for _ in range(base_runs)]
        changed = pool.submit(check, pr, **options)
        return compare([job.result() for job in bases], changed.result())


def safe(text):
    """Make text from untrusted code harmless inside a Markdown code span."""
    return re.sub(r"[^\x20-\x7e]|[`|]", "?", str(text))[:300]


def result_text(code):
    return {None: "did not finish", 0: "passed"}.get(code, f"failed (exit code {code})")


def to_markdown(report):
    """Write the report as a pull request comment."""
    lines = ["## AI Code Checker", ""]
    if report["verdict"] == "fail":
        lines.append("**Needs review.** This pull request does something new that looks risky.")
    elif report["verdict"] == "incomplete":
        lines.append("**Not fully checked.** The new version stopped before its tests ran. This is not a pass.")
    else:
        lines.append("**No new risky behavior** was seen in this run.")
    if report["new"]:
        lines += ["", "| Severity | Stage | New behavior |", "|---|---|---|"]
        for item in report["new"][:50]:
            lines.append(f"| {item['severity']} | {item['stage'] or '-'} | `{safe(item['text'])}` |")
        if len(report["new"]) > 50:
            lines.append(f"\n{len(report['new']) - 50} more are not shown.")
    lines += ["", "| Stage | Before | After |", "|---|---|---|"]
    for stage, code in report["pr_stages"].items():
        lines.append(f"| {stage} | {result_text(report['base_stages'].get(stage))} | {result_text(code)} |")
    lines += ["", "This covers only what happened in this run. It does not prove the code is safe.", ""]
    return "\n".join(lines)
