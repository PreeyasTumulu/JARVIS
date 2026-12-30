"""The marked text of real Windows text fields. They are never shown and never get the focus."""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Iterator
from ctypes import wintypes
from typing import Any

import pytest

from jarvis.platform import com, uia, windows
from jarvis.platform.uia import selected_text  # the real one: conftest puts a fake in its place

TEXT = "The first line.\r\nThe second line."
WS_POPUP, ES_MULTILINE = 0x80000000, 0x0004
WM_SETTEXT, EM_SETSEL, WM_QUIT = 0x000C, 0x00B1, 0x0012
user32 = ctypes.WinDLL("user32")
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]  # fmt: skip
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


@pytest.fixture
def field(request: pytest.FixtureRequest) -> Iterator[int]:
    """A hidden text field with a thread of its own, as in another program."""
    ctypes.WinDLL("kernel32").LoadLibraryW("msftedit.dll")
    made: dict[str, int] = {}
    ready = threading.Event()

    def live() -> None:
        style = WS_POPUP | ES_MULTILINE
        made["thread"] = threading.get_native_id()
        made["field"] = user32.CreateWindowExW(
            0, request.param, None, style, 0, 0, 200, 80, None, None, None, None
        )
        text = ctypes.create_unicode_buffer(TEXT)
        user32.SendMessageW(made["field"], WM_SETTEXT, 0, ctypes.addressof(text))
        ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(message))
        user32.DestroyWindow(made["field"])

    thread = threading.Thread(target=live, daemon=True)
    thread.start()
    assert ready.wait(5)
    yield made["field"]
    user32.PostThreadMessageW(made["thread"], WM_QUIT, 0, 0)
    thread.join(5)


@pytest.mark.parametrize("field", ["EDIT", "RICHEDIT50W"], indirect=True)
def test_what_is_marked_in_a_real_text_field(field: int, monkeypatch: pytest.MonkeyPatch) -> None:
    com._initialize()  # as on Jarvis's own COM thread; importing comtypes does it only once
    client = uia._get().client

    class Focused:
        """The real thing, except that this field has the focus."""

        def __getattr__(self, name: str) -> Any:
            return getattr(client, name)

        def GetFocusedElement(self) -> Any:
            return client.ElementFromHandle(field)

    monkeypatch.setattr(uia._get(), "client", Focused())
    assert selected_text(field, 4000) == ""
    start = 17 if windows.class_name(field) == "Edit" else 16  # a new line is one or two
    user32.SendMessageW(field, EM_SETSEL, start, start + 16)
    assert selected_text(field, 4000) == "The second line."
    assert selected_text(field, 10) == "The second"
    assert selected_text(1, 4000) == ""  # another window
