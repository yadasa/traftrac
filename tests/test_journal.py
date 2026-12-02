import threading
import time

from traftrac.journal import SessionJournal


def test_slow_commits_do_not_block_submission_and_finish_drains_the_ledger():
    entered = threading.Event()
    release = threading.Event()

    class SlowStore:
        def __init__(self):
            self.events = []
            self.closed = None

        def append(self, session, events, seconds):
            entered.set()
            assert release.wait(5)
            self.events.extend(events)

        def finish(self, session, seconds, status):
            self.closed = (seconds, status)

    store = SlowStore()
    journal = SessionJournal(store, "one")
    try:
        journal.submit([{"id": 1}], 1)
        assert entered.wait(2)
        before = time.monotonic()
        journal.submit([{"id": 2}], 2)
        assert time.monotonic() - before < 0.2
        assert journal.pending_events == 2
        journal.finish(3, "complete")
        assert not journal.finished.is_set()
        release.set()
        assert journal.wait(3)
        assert [e["id"] for e in store.events] == [1, 2]
        assert store.closed == (3, "complete")
        assert journal.pending_events == 0
    finally:
        release.set()
        journal.finish(3, "interrupted")
        journal.wait(3)


def test_write_failure_is_visible_and_never_marked_complete():
    class BrokenStore:
        def append(self, *args):
            raise OSError("disk unavailable")

        def finish(self, *args):
            raise AssertionError("failed writes cannot finish successfully")

    journal = SessionJournal(BrokenStore(), "one")
    journal.submit([{"id": 1}], 1)
    journal.finish(1, "complete")
    assert journal.wait(2)
    assert journal.error
    assert journal.pending_events == 1
