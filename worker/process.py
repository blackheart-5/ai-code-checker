"""Does the work for one message from the queue."""
import logging
import time

from api import db, jobs, metrics
from runner.compare import run_and_compare, to_markdown
from runner.job import RepoTooLarge
from worker.github import GitHub, NotAvailable

RETRY_AFTER = 30
RESULTS = {"pass": "Passed", "fail": "Flagged", "incomplete": "Incomplete"}
log = logging.getLogger("worker")


def post(github, run, text):
    # a slow, old check must not replace the result for newer commits
    if db.is_latest(run):
        github.comment(run["pr_number"], f"{text}\nChecked commit {run['head_sha'][:7]}.\n")


def could_not_check(reason):
    return (f"## AI Code Checker\n\n**Not checked.** {reason}\n\n"
            "This is not a pass. Please review the pull request yourself.\n")


def check_pull_request(run):
    """Run the check and comment on the pull request."""
    with GitHub(run["repo"], run["installation_id"]) as github:
        try:
            report = run["report"]
            if report is None:      # not None if we crashed after saving it
                start = time.monotonic()
                report = run_and_compare(github.download(run["base_sha"]), github.download(run["head_sha"]))
                db.save_report(run["id"], report)
                metrics.record(CheckTime=time.monotonic() - start, **{RESULTS[report["verdict"]]: 1})
            post(github, run, to_markdown(report))
        except (RepoTooLarge, NotAvailable) as error:
            # trying again would not help
            post(github, run, could_not_check(str(error)))
            return str(error)
    return None


def tell_pull_request(run, reason):
    """Say that the check did not happen, if we still can."""
    try:
        with GitHub(run["repo"], run["installation_id"]) as github:
            post(github, run, could_not_check(reason))
    except Exception:
        log.exception("Run %s: could not comment", run["id"])


def handle(message):
    """Process one message. Delete it only after the result is saved."""
    run = db.claim(int(message["Body"]))
    if run is None:
        log.info("Run %s: nothing to do", message["Body"])
        jobs.delete(message)
        return
    log.info("Run %s: checking %s #%s", run["id"], run["repo"], run["pr_number"])
    metrics.record(QueueWait=(run["started_at"] - run["queued_at"]).total_seconds())
    try:
        problem = check_pull_request(run)
        db.finish(run["id"], problem)
    except Exception as error:
        log.exception("Run %s: try %s failed", run["id"], run["attempts"])
        metrics.record(Error=1)
        if run["attempts"] >= db.MAX_ATTEMPTS:
            db.finish(run["id"], f"{type(error).__name__}: {error}")
            tell_pull_request(run, "Something went wrong on our side.")
        else:
            db.try_again(run["id"], f"{type(error).__name__}: {error}")
        # not deleted: the queue shows it again, or moves it to the dead-letter queue
        jobs.retry_in(message, RETRY_AFTER)
        return
    jobs.delete(message)
    log.info("Run %s: finished%s", run["id"], f" ({problem})" if problem else "")


def tidy():
    """Repair runs that a crash left in the wrong state."""
    for run_id in db.waiting_too_long():
        log.info("Run %s: queued again", run_id)
        jobs.send(run_id)
    for run in db.give_up_on_lost_runs():
        log.error("Run %s: gave up", run["id"])
        tell_pull_request(run, "Something went wrong on our side.")
