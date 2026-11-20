"""Windows message loop driven exclusively by synthetic messages."""

import ctypes
from collections.abc import Callable
from ctypes import wintypes
from enum import IntEnum
from threading import Event, Thread, get_native_id

_WM_QUIT = 0x0012
_WM_SYNTHETIC_EVENT = 0x8000


class SyntheticEvent(IntEnum):
    APP_A = 1
    APP_B = 2
    LOCK = 3
    SLEEP = 4
    RESUME = 5


class WindowsMessageLoop:
    def __init__(self, on_event: Callable[[SyntheticEvent], None]) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._peek = user32.PeekMessageW
        self._peek.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self._peek.restype = wintypes.BOOL
        self._get = user32.GetMessageW
        self._get.argtypes = self._peek.argtypes[:-1]
        self._get.restype = ctypes.c_int
        self._post = user32.PostThreadMessageW
        self._post.argtypes = [
            wintypes.DWORD,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self._post.restype = wintypes.BOOL

        self._on_event = on_event
        self._ready = Event()
        self._stopping = Event()
        self._thread_id: int | None = None
        self._error: Exception | None = None
        self._thread = Thread(
            target=self._run, name="jarvis-windows-spike", daemon=True
        )

    def start(self, timeout: float = 3.0) -> None:
        self._thread.start()
        if not self._ready.wait(timeout):
            self.stop(timeout)
            raise TimeoutError("Windows message queue was not ready in time")
        if self._error is not None:
            raise RuntimeError("Windows message loop failed") from self._error

    def send(self, event: SyntheticEvent) -> None:
        if (
            self._stopping.is_set()
            or not self._ready.is_set()
            or not self._thread.is_alive()
        ):
            raise RuntimeError("Windows message loop is not accepting events")
        self._post_message(_WM_SYNTHETIC_EVENT, int(SyntheticEvent(event)))

    def stop(self, timeout: float = 3.0) -> None:
        self._stopping.set()
        if self._thread.ident is None:
            return
        post_error = None
        if (
            self._thread.is_alive()
            and self._ready.is_set()
            and self._thread_id is not None
        ):
            try:
                self._post_message(_WM_QUIT)
            except OSError as error:
                # The worker may exit before the quit message reaches its queue.
                post_error = error
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise TimeoutError(
                "Windows message loop did not stop in time"
            ) from post_error
        if self._error is not None:
            raise RuntimeError("Windows message loop failed") from self._error

    def _post_message(self, message: int, payload: int = 0) -> None:
        if not self._post(self._thread_id, message, payload, 0):
            raise ctypes.WinError(ctypes.get_last_error())

    def _run(self) -> None:
        try:
            message = wintypes.MSG()
            # PeekMessage creates this thread's queue even when it returns no message.
            self._peek(ctypes.byref(message), None, 0, 0, 0)
            self._thread_id = get_native_id()
            self._ready.set()
            while not self._stopping.is_set():
                result = self._get(ctypes.byref(message), None, 0, 0)
                if result == -1:
                    raise ctypes.WinError(ctypes.get_last_error())
                if result == 0 or self._stopping.is_set():
                    return
                if message.message == _WM_SYNTHETIC_EVENT:
                    try:
                        event = SyntheticEvent(message.wParam)
                    except ValueError:
                        continue
                    self._on_event(event)
        except Exception as error:
            self._error = error
        finally:
            self._ready.set()
