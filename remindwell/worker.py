"""The always-running worker, used on your own computer.

One loop writes emails and another sends them, so slow AI answers never delay sending.
"""
import logging
import threading

from .config import settings
from .db import init_db
from .work import recover, send_one, write_some

log = logging.getLogger("remindwell.worker")


def loop(stop, step, busy_wait):
    while not stop.is_set():
        try:
            worked = step()
            stop.wait(busy_wait if worked else max(settings.poll_seconds, 0.2))
        except Exception as exc:
            # Only the error type is logged, because messages could contain customer data.
            log.error("Worker step failed: %s", type(exc).__name__)
            stop.wait(3)


def run(stop):
    init_db()
    threads = [threading.Thread(target=loop, args=(stop, write_some, 0.1), daemon=True),
               threading.Thread(target=loop, args=(stop, send_one, max(settings.send_interval, 0.1) if settings.send_mode == "live" else 0.01), daemon=True)]
    for thread in threads:
        thread.start()
    while not stop.is_set():
        try:
            recover()
        except Exception as exc:
            log.error("Recovery failed: %s", type(exc).__name__)
        stop.wait(30)
    for thread in threads:
        thread.join(timeout=2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings.validate()
    finished = threading.Event()
    try:
        run(finished)
    except KeyboardInterrupt:
        finished.set()
