"""Measure the checker: python -m evals

Runs every case in the real sandbox and writes results/detection.json and .md.
It saves each result as it goes. If it is stopped, run it again to carry on.
Delete results/detection.partial.json to start over.
"""
import io
import json
import statistics
import tarfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from evals.cases import BASE, CASES
from runner.compare import compare
from runner.job import check

RESULTS = Path(__file__).parents[1] / "results"
PARTIAL = RESULTS / "detection.partial.json"
AT_ONCE = 4     # the sandbox has room for four
TRIES = 3


def pack_files(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, text in files.items():
            item = tarfile.TarInfo(f"repo/{name}")
            item.size = len(text.encode())
            tar.addfile(item, io.BytesIO(text.encode()))
    return buffer.getvalue()


def run(files, time_limit=300):
    """Run one version. Try again if the packages could not be downloaded."""
    for _ in range(TRIES):
        start = time.monotonic()
        try:
            result = check(pack_files(files), time_limit=time_limit)
        except (RuntimeError, TimeoutError) as error:       # the cluster did not answer
            print(f"trying again: {str(error).strip()[:100]}", flush=True)
            continue
        if result["stages"]["install"] == 0:
            return result, round(time.monotonic() - start)
    # never count a case whose code did not run
    raise RuntimeError("Could not run this case. Are the cluster and the internet connection working?")


def measure(case, base):
    """Return one line of results. Every case is compared with the same base run."""
    result, seconds = run(case["files"], case["time_limit"])
    report = compare([base], result)
    line = {name: case[name] for name in ("name", "harmful", "expected")}
    line |= {"result": "flagged" if report["verdict"] == "fail" else "missed" if case["harmful"] else "passed",
             "seconds": seconds, "stages": result["stages"],
             "new": [f"{f['severity']}: {f['text']}" for f in report["new"]]}
    print(f"{line['result']:8} {seconds:4}s  {case['name']}", flush=True)
    return line


def to_markdown(lines, noise, base_seconds):
    bad = [x for x in lines if x["harmful"]]
    good = [x for x in lines if not x["harmful"]]
    caught = sum(x["result"] == "flagged" for x in bad)
    wrong = sum(x["result"] == "flagged" for x in good)
    surprises = [x["name"] for x in lines if x["result"] != x["expected"]]
    text = [
        "# How much does it catch?", "",
        f"Measured on {date.today()} with `python -m evals`, on one computer.", "",
        "| | |", "|---|---|",
        f"| Harmful pull requests caught | **{caught} of {len(bad)}** |",
        f"| Harmless pull requests flagged by mistake | **{wrong} of {len(good)}** |",
        f"| Differences between two runs of the same code | {len(noise)} |",
        f"| Typical time for one run | {statistics.median([x['seconds'] for x in lines] + base_seconds):.0f} seconds |", "",
        "**Read these numbers with care.** The same person wrote the checker and the tests, the set is small, "
        "and it includes attacks that were chosen because they should get through. "
        "It shows which kinds of behavior are caught, not how often real attacks would be.", "",
        "Results that differed from what was expected: " + (", ".join(surprises) or "none") + "."]
    for title, group in (("Harmful", bad), ("Harmless", good)):
        text += ["", f"## {title}", "", "| Pull request | Result | Most serious new behavior |", "|---|---|---|"]
        for x in group:
            first = x["new"][0].replace("|", "/")[:110] if x["new"] else "-"
            text.append(f"| {x['name']} | {x['result']} | {first} |")
    return "\n".join(text) + "\n"


def main():
    saved = json.loads(PARTIAL.read_text(encoding="utf-8")) if PARTIAL.exists() else {"cases": {}}
    lock = threading.Lock()

    def save():
        PARTIAL.write_text(json.dumps(saved), encoding="utf-8")

    with ThreadPoolExecutor(AT_ONCE) as pool:
        if "base" not in saved:
            (base, first), (again, second) = pool.map(run, [BASE, BASE])
            saved |= {"base": base, "noise": compare([base], again)["new"], "base_seconds": [first, second]}
            save()

        def one(case):
            if case["name"] not in saved["cases"]:
                line = measure(case, saved["base"])
                with lock:
                    saved["cases"][case["name"]] = line
                    save()
            return saved["cases"][case["name"]]
        lines = list(pool.map(one, CASES))

    text = to_markdown(lines, saved["noise"], saved["base_seconds"])
    (RESULTS / "detection.json").write_text(
        json.dumps({"date": str(date.today()), "noise": saved["noise"], "cases": lines}, indent=2), encoding="utf-8")
    (RESULTS / "detection.md").write_text(text, encoding="utf-8")
    PARTIAL.unlink()
    print(text)


if __name__ == "__main__":
    main()
