"""Run a single local server, retrying crashes with capped backoff."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager


@contextmanager
def exclusive(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "server.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SystemExit(73) from exc
        yield


def main():
    delay = 2
    while True:
        started = time.monotonic()
        child = subprocess.Popen([sys.executable, "-m", "traftrac.server", *sys.argv[1:]])
        try:
            status = child.wait()
        except KeyboardInterrupt:
            return
        if status in (0, 2, 73):
            return
        delay = 2 if time.monotonic() - started > 60 else min(delay * 2, 60)
        time.sleep(delay)


if __name__ == "__main__":
    main()
