"""Takes checks from the queue, one at a time."""
import logging
import os
import signal
import threading

from api import jobs
from worker.process import handle, tidy

log = logging.getLogger("worker")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for name in ("GITHUB_APP_ID", "GITHUB_PRIVATE_KEY_FILE"):
        os.environ[name]        # stop now if a setting is missing

    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())     # finish the current check first

    log.info("Waiting for work")
    while not stop.is_set():
        try:
            tidy()
            message = jobs.receive()
            if message:
                handle(message)
        except Exception:
            # the database or queue is down for a moment: wait, then carry on
            log.exception("Trying again in 5 seconds")
            stop.wait(5)


if __name__ == "__main__":
    main()
