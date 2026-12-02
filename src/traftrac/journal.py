"""Bounded persistence queue: slow storage must not stall detector sampling."""

from __future__ import annotations

import queue
import threading
import time


class SessionJournal:
    def __init__(self, store, session_id):
        self.store, self.session_id = store, session_id
        self.jobs = queue.Queue(maxsize=256)
        self.lock = threading.Lock()
        self.closing = threading.Event()
        self.finished = threading.Event()
        self.pending_events = 0
        self.pending_since = 0
        self.duration = 0
        self.saved_duration = 0
        self.final = None
        self.error = ""
        self.worker = threading.Thread(target=self._run, name="count-journal", daemon=True)
        self.worker.start()

    def submit(self, events, duration):
        if self.error or self.closing.is_set():
            raise ValueError(self.error or "This count is finishing.")
        with self.lock:
            self.duration = max(self.duration, duration)
            if events:
                if not self.pending_events:
                    self.pending_since = time.monotonic()
                try:
                    self.jobs.put_nowait(("events", (list(events), duration)))
                except queue.Full as exc:
                    self.error = "Storage is too slow. The count stopped; review unsaved events."
                    raise ValueError(self.error) from exc
                self.pending_events += len(events)

    def coverage(self, operation, *args):
        try:
            self.jobs.put_nowait((operation, args))
        except queue.Full as exc:
            self.error = "Storage is too slow to record camera coverage."
            raise ValueError(self.error) from exc

    def finish(self, duration, status):
        self.final = (duration, status)
        self.closing.set()

    def wait(self, timeout=20):
        return self.finished.wait(timeout)

    def _run(self):
        try:
            while not self.closing.is_set() or not self.jobs.empty():
                try:
                    item = self.jobs.get(timeout=0.2)
                except queue.Empty:
                    with self.lock:
                        duration = self.duration
                    if not self.closing.is_set() and duration - self.saved_duration >= 10:
                        self.store.append(self.session_id, [], duration)
                        self.saved_duration = duration
                    continue
                batch = [item]
                while len(batch) < 64:
                    try:
                        batch.append(self.jobs.get_nowait())
                    except queue.Empty:
                        break
                events = [event for kind, args in batch if kind == "events" for event in args[0]]
                duration = max(
                    (args[1] for kind, args in batch if kind == "events"), default=self.duration
                )
                if events:
                    self.store.append(self.session_id, events, duration)
                    with self.lock:
                        self.pending_events -= len(events)
                        if not self.pending_events:
                            self.pending_since = 0
                    self.saved_duration = max(self.saved_duration, duration)
                for kind, args in batch:
                    if kind != "events":
                        getattr(self.store, kind)(*args)
                    self.jobs.task_done()
            if self.final:
                self.store.finish(self.session_id, *self.final)
        except Exception:
            self.error = "Counts could not be saved. Stop and check local storage."
        finally:
            self.finished.set()
