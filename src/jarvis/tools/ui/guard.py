"""Risk rules for generic UI automation (click, type_text, press_keys).

A generic click can press Send or Delete, so these tools ask first except inside apps you list in
`safety.trusted_ui_apps`, and even there a target that looks destructive asks. Some apps are
never trusted, whatever the config says: in a messaging app typing plus Enter sends a message
(send_whatsapp exists so that always reads the message back first), and in a terminal it runs a
command. A few are off limits entirely. This is a heuristic on names, not a guarantee (RISKS.md R6).
"""

from __future__ import annotations

import re

from jarvis.config import SafetySettings
from jarvis.tools.base import FINAL, MAY_BE_FINAL, Risk
from jarvis.tools.ui.keys import KeyCombo

# Executable names (without .exe, compared case-insensitively).
TERMINALS = {
    "windowsterminal",
    "wt",
    "openconsole",
    "conhost",
    "cmd",
    "powershell",
    "pwsh",
    "wsl",
    "mintty",
}
ALWAYS_ASK = TERMINALS | {
    "whatsapp",
    "whatsapp.root",
    "telegram",
    "signal",
    "slack",
    "discord",
    "ms-teams",
    "teams",
    "outlook",
    "olk",
    "thunderbird",
}
# Apps with a message box that Enter sends, for "send it". WhatsApp has a tool of its own.
SENDS_WITH_ENTER = {"claude", "telegram", "signal", "slack", "discord", "ms-teams", "teams"}
BLOCKED = {
    "regedit": "Registry Editor",
    "mmc": "management consoles (disk management, services, devices)",
    "credentialuibroker": "Windows sign-in prompts",
    "consent": "administrator prompts",
    "keepass": "password managers",
    "keepassxc": "password managers",
    "1password": "password managers",
    "bitwarden": "password managers",
    "lastpass": "password managers",
    "dashlane": "password managers",
}

# In a browser Enter can send a form, a post, or a chat message, and Jarvis cannot see which.
BROWSERS = {"chrome", "msedge", "brave", "firefox", "opera", "vivaldi", "arc", "zen"}
FILE_MANAGERS = {"", "explorer", "totalcmd64", "files", "dopus"}  # "Format" erases a drive there
OWN_TOOLS = "messages and commands are only sent through their own tools, which read them back"

DESTRUCTIVE = re.compile(
    r"\b(send|delete|remove|erase|discard|don'?t save|uninstall|format|reset|buy|pay|purchase|"
    r"order|checkout|check out|submit|transfer|empty|clear|close|exit|quit|sign out|log ?out|"
    r"restart|shut ?down|overwrite|replace|post|publish|unsubscribe|deactivate)\b",
    re.IGNORECASE,
)
# Of those, what takes something away or costs money. Sending and closing are not in it: a message
# is read back before you say yes, and an app asks about unsaved work itself.
GONE_FOR_GOOD = re.compile(
    r"\b(delete|erase|discard|don'?t save|uninstall|reset|empty|overwrite|deactivate|buy|pay|"
    r"purchase|checkout|check out|transfer|(?:place|complete|confirm) (?:\w+ )?order|order now)\b",
    re.IGNORECASE,
)
DESTRUCTIVE_KEYS = {
    "Alt+F4",
    "Ctrl+W",
    "Ctrl+Shift+W",
    "Ctrl+Q",
    "Ctrl+F4",
    "Delete",
    "Shift+Delete",
}


def app_ui_risk(
    app: str, exe: str, safety: SafetySettings, *, granted: bool = False
) -> tuple[Risk, str | None]:
    """How much permission generic UI actions in this app need, before looking at the target.
    `granted`: you said yes to working in this app for the task that is running (ADR-111)."""
    key = exe.casefold()
    if key in BLOCKED:
        return Risk.BLOCKED, f"UI automation is not allowed in {BLOCKED[key]}"
    if key in ALWAYS_ASK or app.casefold() in ALWAYS_ASK:
        return Risk.CONFIRM, f"{app} can send messages or run commands, so this always asks"
    trusted = {name.casefold() for name in safety.trusted_ui_apps}
    if granted or app.casefold() in trusted:
        return Risk.SAFE, None
    return Risk.CONFIRM, f"you have not allowed clicking and typing in {app}, see Your apps"


def operate_risk(app: str, exe: str) -> tuple[Risk, str | None]:
    """Whether Jarvis may work through a task in this app at all. It always asks first."""
    key = exe.casefold()
    if key in BLOCKED:
        return Risk.BLOCKED, f"UI automation is not allowed in {BLOCKED[key]}"
    if key in ALWAYS_ASK or app.casefold() in ALWAYS_ASK:
        return Risk.BLOCKED, f"Jarvis does not work on its own in {app}: {OWN_TOOLS}"
    return Risk.CONFIRM, "it will click and type there by itself, and ask before anything risky"


def enter_risk(exe: str) -> tuple[Risk, str | None]:
    """Pressing Enter while working through a task."""
    if exe.casefold() in BROWSERS:
        return Risk.CONFIRM, "Enter in a browser can send or submit something"
    return Risk.SAFE, None


def target_risk(label: str, *, kind: str = "", exe: str = "") -> tuple[Risk, str | None]:
    """`kind` and `exe` say what it is and where, when that is known."""
    if kind == "menu item" and label.strip() == "Format" and exe.casefold() not in FILE_MANAGERS:
        return Risk.SAFE, None  # opens the menu with fonts and word wrap
    if kind in ("field", "document"):
        return Risk.SAFE, None  # the box "Replace with:" only gets the cursor
    if kind == "menu item" and re.fullmatch(r"replace(?:\.\.\.|\u2026)", label.strip(), re.I):
        return Risk.SAFE, None  # the dots mean that it opens a dialog, and replaces nothing yet
    if DESTRUCTIVE.search(label):
        return Risk.CONFIRM, f"'{label}' looks like it sends, deletes, buys, or closes something"
    return Risk.SAFE, None


def final_words(label: str, rating: tuple[Risk, str | None]) -> str:
    """What the question says about a control that deletes or pays, or nothing (ADR-164). `rating`
    is what target_risk said of it: a box called "Delete after" is only a box."""
    risky = rating[0] is not Risk.SAFE and GONE_FOR_GOOD.search(label)
    return MAY_BE_FINAL if risky else ""


# These change only what you see, or how large.
VIEW_KEYS = {"PageUp", "PageDown", "Ctrl+Plus", "Ctrl+Minus", "Ctrl+0", "F11"}


def only_looks(combos: list[KeyCombo]) -> bool:
    return bool(combos) and all(combo.label in VIEW_KEYS for combo in combos)


def keys_final(combos: list[KeyCombo]) -> str:
    """Shift+Delete skips the recycle bin."""
    return FINAL if any(combo.label == "Shift+Delete" for combo in combos) else ""


def keys_risk(combos: list[KeyCombo]) -> tuple[Risk, str | None]:
    risky = [combo.label for combo in combos if combo.label in DESTRUCTIVE_KEYS]
    if risky:
        return Risk.CONFIRM, f"{risky[0]} can close or delete things"
    return Risk.SAFE, None


def mouse_risk(how: str, exe: str) -> tuple[Risk, str | None]:
    """In a file manager a double click starts programs, and dragging moves files."""
    if how in ("double", "drag") and exe.casefold() in FILE_MANAGERS:
        what = "can start a program" if how == "double" else "moves files"
        return Risk.CONFIRM, f"a {'double click' if how == 'double' else 'drag'} here {what}"
    return Risk.SAFE, None


def combine(*ratings: tuple[Risk, str | None]) -> tuple[Risk, str | None]:
    """The highest risk, with the reason that goes with it."""
    risk, reason = Risk.SAFE, None
    for level, why in ratings:
        if level.rank > risk.rank:
            risk, reason = level, why
    return risk, reason
