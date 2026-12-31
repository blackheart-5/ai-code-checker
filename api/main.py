"""Receives messages from GitHub, saves each pull request and queues a check."""
import hashlib
import hmac
import json
import logging
import os

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from api import db, jobs

WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"].encode()
if not WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET is empty, so anyone could fake a message from GitHub")
ACTIONS = {"opened", "synchronize", "reopened"}
MAX_BODY = 5_000_000

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
log = logging.getLogger("uvicorn.error")


def signature_is_valid(body, signature):
    """Check that GitHub sent this exact body, using our shared secret."""
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


async def read_body(request):
    """Read the body, but stop if it is too big. We don't know who sent it yet."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise HTTPException(413, "Too large")
    return bytes(body)


def save_and_queue(run):
    run_id = db.save_run(run)
    if run_id is not None:
        try:
            jobs.send(run_id)
        except (BotoCoreError, ClientError):
            # the run is saved, and the worker queues it again if it waits too long
            log.exception("Could not queue run %s", run_id)
    return run_id


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/webhooks/github", status_code=202)
async def github_webhook(request: Request):
    body = await read_body(request)
    if not signature_is_valid(body, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(401, "Bad signature")

    event = json.loads(body)
    if (request.headers.get("X-GitHub-Event") != "pull_request"
            or event["action"] not in ACTIONS):
        return {"result": "ignored"}

    pr = event["pull_request"]
    run_id = await run_in_threadpool(save_and_queue, {
        "delivery_id": request.headers["X-GitHub-Delivery"],
        "repo": event["repository"]["full_name"],
        "pr_number": pr["number"],
        "installation_id": event["installation"]["id"],
        "base_sha": pr["base"]["sha"],
        "head_sha": pr["head"]["sha"],
    })
    if run_id is None:
        return {"result": "duplicate"}
    return {"result": "queued", "run_id": run_id}
