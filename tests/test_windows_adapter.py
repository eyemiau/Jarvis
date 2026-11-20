import sys
from queue import Queue
from threading import Event, get_native_id

import pytest

from jarvis.platform.windows import SyntheticEvent, WindowsMessageLoop

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(
        sys.platform != "win32", reason="Requires Windows message queues"
    ),
]


def test_synthetic_messages_are_delivered_in_order_on_worker_thread():
    received = Queue()
    loop = WindowsMessageLoop(lambda event: received.put((event, get_native_id())))
    try:
        loop.start()
        for event in SyntheticEvent:
            loop.send(event)
        for event in SyntheticEvent:
            actual, thread_id = received.get(timeout=3)
            assert actual is event
            assert thread_id != get_native_id()
    finally:
        loop.stop()

    loop.stop()
    with pytest.raises(RuntimeError, match="not accepting"):
        loop.send(SyntheticEvent.APP_A)


def test_start_times_out_and_cancels_late_worker(monkeypatch):
    release = Event()
    loop = WindowsMessageLoop(lambda event: pytest.fail("Unexpected event"))
    peek = loop._peek

    def delayed_peek(*args):
        if not release.wait(2):
            raise TimeoutError("Test did not release worker")
        return peek(*args)

    monkeypatch.setattr(loop, "_peek", delayed_peek)
    try:
        with pytest.raises(TimeoutError):
            loop.start(timeout=0.02)
    finally:
        release.set()
        loop.stop()


def test_stop_times_out_while_callback_is_blocked():
    entered = Event()
    release = Event()

    def callback(event):
        entered.set()
        if not release.wait(2):
            raise TimeoutError("Test did not release callback")

    loop = WindowsMessageLoop(callback)
    try:
        loop.start()
        loop.send(SyntheticEvent.APP_A)
        assert entered.wait(2)
        with pytest.raises(TimeoutError, match="did not stop"):
            loop.stop(timeout=0.02)
    finally:
        release.set()
        loop.stop()
