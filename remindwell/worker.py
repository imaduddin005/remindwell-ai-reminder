import logging
import threading
import time

from .config import settings
from .db import init_db
from .work import recover, send_one, write_one

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def write_loop(stop):
    while not stop.is_set():
        try:
            if not write_one():
                stop.wait(max(settings.poll_seconds, 0.2))
        except Exception as exc:
            logging.error("Writing cycle failed: %s", type(exc).__name__)
            stop.wait(3)


def run(stop):
    settings.validate()
    init_db()
    writer = threading.Thread(target=write_loop, args=(stop,), daemon=True)
    writer.start()
    last_business = None
    next_send = 0.0
    next_recovery = 0.0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_recovery:
                recover()
                next_recovery = time.monotonic() + 30
            sent = None
            if time.monotonic() >= next_send:
                sent = send_one(last_business)
                if sent:
                    last_business = sent
                    next_send = time.monotonic() + max(settings.send_interval, 0.1)
            if not sent:
                stop.wait(max(settings.poll_seconds, 0.2))
        except Exception as exc:
            # Avoid logging customer data, provider responses or credentials.
            logging.error("Worker cycle failed: %s", type(exc).__name__)
            stop.wait(3)
    writer.join(timeout=2)


def main():
    stop = threading.Event()
    try:
        run(stop)
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()
