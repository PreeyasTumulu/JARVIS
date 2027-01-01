"""One pair of hands (ADR-176): the mouse, the keyboard, and the window in front.

Two requests can run at once, but only one of them may click and type. The first that needs the
hands keeps them until its turn is over, also while the model thinks between two steps: whatever is
typed next has to land in the window it opened, and not in one that somebody else brought up.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

# They open windows, press, type, or read what is in front. Everything else (questions, files,
# timers, the web search, the news, what Claude does) goes on beside them.
NEEDS_HANDS = frozenset(
    {
        "arrange_window", "open_settings", "start_mode", "end_mode", "operate_app",
        "work_across_apps", "show_me_how",
        "open_app", "focus_app", "close_app", "open_notes", "calculator_show", "open_file",
        "get_selected_file", "vscode_open", "claude_open", "claude_new", "claude_app",
        "claude_chat", "ssh_connect", "play_spotify", "rewrite_selection", "improve_prompt",
        "search_site", "search_here", "play_youtube", "video_control", "open_url",
        "type_text", "click", "set_control", "drag", "press_keys", "scroll",
        "read_window_text", "read_screen",
        "browser_open", "browser_read", "browser_click", "browser_type", "browser_tab",
        "send_whatsapp", "call_contact", "whatsapp_open", "whatsapp_read", "whatsapp_reply",
        "whatsapp_learn_names",
        "reply_email", "write_email", "send_email", "add_event", "move_event", "save_event",
        "sheet_total", "sheet_sort", "sheet_highlight", "sheet_chart", "undo_sheet",
    }
)  # fmt: skip


class Hands:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._whose = ""
        self._using = 0
        self._turns: set[str] = set()
        self._waiting: set[str] = set()

    @property
    def whose(self) -> str:
        """The turn that has them now, or ""."""
        return self._whose

    def waits(self, turn_id: str) -> bool:
        return turn_id in self._waiting

    @contextmanager
    def turn(self, turn_id: str) -> Iterator[None]:
        """While it lasts, that turn keeps them from its first use on. What it leaves running at
        its end, such as a message on its way, has them until it is done."""
        self._turns.add(turn_id)
        try:
            yield
        finally:
            self._turns.discard(turn_id)
            self._let_go()

    @asynccontextmanager
    async def use(self, turn_id: str) -> AsyncIterator[None]:
        """For one tool. Waits while another turn has them."""
        if self._whose != turn_id:
            self._waiting.add(turn_id)
            try:
                await self._lock.acquire()
            finally:
                self._waiting.discard(turn_id)
            self._whose = turn_id
        self._using += 1
        try:
            yield
        finally:
            self._using -= 1
            self._let_go()

    def _let_go(self) -> None:
        if self._whose and not self._using and self._whose not in self._turns:
            self._whose = ""
            self._lock.release()
