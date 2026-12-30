"""The apps you allow, from the Apps tab of the chat window (ADR-137).

Two switches for each app: it opens without asking, and Jarvis clicks, types, and presses keys in
it without asking. They start from `[safety] app_allowlist` and `trusted_ui_apps`, and what you
switch is kept in your data folder and counts before those lists.

Only the page changes them. The model has no tool for it, so nothing a web page or a message says
can switch an app on. What the policy never allows stays that way: messaging apps and terminals
always ask before a click, and sign-in windows and password managers are off limits.
"""

from __future__ import annotations

from typing import Any, Literal

from jarvis.config import SafetySettings
from jarvis.storage.repositories import Preferences
from jarvis.tools.apps.index import AppIndex
from jarvis.tools.base import Risk
from jarvis.tools.ui import guard

What = Literal["open", "control"]
PREFERENCE = "apps.allowed"


class AllowedApps:
    def __init__(self, safety: SafetySettings, prefs: Preferences, apps: AppIndex) -> None:
        self._safety = safety
        self._prefs = prefs
        self._apps = apps
        self._from_config: dict[What, list[str]] = {
            "open": list(safety.app_allowlist),
            "control": list(safety.trusted_ui_apps),
        }
        self._apply()

    def _switched(self) -> dict[str, dict[str, bool]]:
        saved = self._prefs.get(PREFERENCE)
        saved = saved if isinstance(saved, dict) else {}
        return {what: dict(saved.get(what) or {}) for what in ("open", "control")}

    def _apply(self) -> None:
        """Write the lists the policy gate reads. They stay the same objects, so every part that
        holds the settings sees the change at once."""
        switched = self._switched()
        for what, target in (
            ("open", self._safety.app_allowlist),
            ("control", self._safety.trusted_ui_apps),
        ):
            names = {name.casefold(): name for name in self._from_config[what]}  # type: ignore[index]
            for name, on in switched[what].items():
                names.pop(name.casefold(), None)
                if on:
                    names[name.casefold()] = name
            target[:] = names.values()

    async def names(self) -> list[str]:
        """Every installed app, and the listed ones Windows does not show as an app."""
        entries = await self._apps.entries()
        known = {entry.name.casefold(): entry.name for entry in entries.values()}
        for name in (*self._safety.app_allowlist, *self._safety.trusted_ui_apps):
            known.setdefault(name.casefold(), name)
        return sorted(known.values(), key=str.casefold)

    async def _never(self, name: str) -> str | None:
        """Why an app can never be clicked and typed in without asking, or None."""
        entry = await self._apps.get(name)
        exe = self._apps.process_name(entry, name) or name
        risk, reason = guard.app_ui_risk(name, exe, self._safety, granted=True)
        return None if risk is Risk.SAFE else reason

    async def listing(self) -> list[dict[str, Any]]:
        opens = {name.casefold() for name in self._safety.app_allowlist}
        controls = {name.casefold() for name in self._safety.trusted_ui_apps}
        return [
            {
                "name": name,
                "open": name.casefold() in opens,
                "control": name.casefold() in controls and never is None,
                "locked": never,
            }
            for name in await self.names()
            for never in [await self._never(name)]
        ]

    async def switch(self, name: str, what: What, on: bool) -> str:
        """Change one switch. Returns the app's own name; ValueError says what is wrong."""
        known = {app.casefold(): app for app in await self.names()}
        app = known.get(name.casefold())
        if app is None:
            raise ValueError(f"There is no app called '{name}'.")
        never = await self._never(app) if what == "control" and on else None
        if never is not None:
            raise ValueError(f"{never}.")
        switched = self._switched()
        switched[what] = {
            other: state
            for other, state in switched[what].items()
            if other.casefold() != app.casefold()
        }
        switched[what][app] = on
        self._prefs.set(PREFERENCE, switched)
        self._apply()
        return app

    async def open_all(self) -> int:
        """Let every app that is installed now open without asking. One you install later asks."""
        names = await self.names()
        switched = self._switched()
        switched["open"] = dict.fromkeys(names, True)
        self._prefs.set(PREFERENCE, switched)
        self._apply()
        return len(names)

    def reset(self) -> None:
        """Back to the lists in the config files."""
        self._prefs.set(PREFERENCE, {})
        self._apply()
