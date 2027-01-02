"""The things the orb's dots can turn into: a letter, a clock, a folder (ADR-162).

Each one is a few lines on a grid of 24 by 24, y pointing down. `points` spreads the dots evenly
along those lines, so every icon is made of the same 96 dots as the sphere.
"""

from __future__ import annotations

import math
from functools import lru_cache
from itertools import pairwise

Point = tuple[float, float]
Line = list[Point]

GRID = 24


def arc(x: float, y: float, radius: float, start: float = 0.0, end: float = 1.0) -> Line:
    """Part of a circle, in turns clockwise from the right."""
    steps = max(2, math.ceil(abs(end - start) * 32))
    turns = [2 * math.pi * (start + (end - start) * i / steps) for i in range(steps + 1)]
    return [(x + math.cos(a) * radius, y + math.sin(a) * radius) for a in turns]


def box(left: float, top: float, right: float, bottom: float) -> Line:
    return [(left, top), (right, top), (right, bottom), (left, bottom), (left, top)]


def _rays(count: int, near: float, far: float) -> list[Line]:
    turns = [2 * math.pi * i / count for i in range(count)]
    return [
        [
            (12 + math.cos(a) * near, 12 + math.sin(a) * near),
            (12 + math.cos(a) * far, 12 + math.sin(a) * far),
        ]
        for a in turns
    ]


ICONS: dict[str, list[Line]] = {
    "mail": [box(3, 6, 21, 18), [(3.5, 7), (12, 13.5), (20.5, 7)]],
    "clock": [arc(12, 12, 9), [(12, 6.5), (12, 12.5), (16, 14.5)]],
    "bell": [
        [(4, 17.5), (6, 15), (6, 10.5), *arc(12, 10, 6, 0.5, 1.0), (18, 15), (20, 17.5), (4, 17.5)],
        [(10, 20.5), (14, 20.5)],
    ],
    "music": [[(9, 17.5), (9, 5), (20, 3), (20, 15.5)], arc(6.2, 17.5, 2.8), arc(17.2, 15.5, 2.8)],
    "folder": [[(3, 19), (3, 5.5), (9, 5.5), (11, 8.5), (21, 8.5), (21, 19), (3, 19)]],
    "file": [
        [(6, 3), (14, 3), (18.5, 7.5), (18.5, 21), (6, 21), (6, 3)],
        [(9, 12), (15.5, 12)],
        [(9, 16), (15.5, 16)],
    ],
    "clipboard": [
        [(9, 5), (5.5, 5), (5.5, 21), (18.5, 21), (18.5, 5), (15, 5)],
        box(9, 3, 15, 7),
        [(9, 12), (15, 12)],
        [(9, 16), (15, 16)],
    ],
    "check": [[(4, 13), (9.5, 18.5), (20, 6)]],
    "mic": [
        [(9, 11), (9, 6), *arc(12, 6, 3, 0.5, 1.0), (15, 11), *arc(12, 11, 3, 0.0, 0.5)],
        arc(12, 11, 6.5, 0.0, 0.5),
        [(12, 17.5), (12, 21)],
    ],
    "phone": [box(7, 3, 17, 21), [(10.5, 18), (13.5, 18)]],
    "moon": [[*arc(12, 12, 9, 0.02, 0.73), *reversed(arc(16.5, 7.5, 7.6, 0.15, 0.6))]],
    "sun": [arc(12, 12, 4.2), *_rays(8, 7, 10)],
    "screen": [box(3, 4, 21, 16), [(12, 16), (12, 20)], [(8, 20), (16, 20)]],
    "window": [box(3, 4, 21, 20), [(3, 8.5), (21, 8.5)]],
    "sheet": [
        box(4, 4, 20, 20),
        [(4, 9.5), (20, 9.5)],
        [(4, 14.8), (20, 14.8)],
        [(10, 4), (10, 20)],
    ],
    "send": [[(3, 11.5), (21, 3), (14, 21), (10.5, 14), (3, 11.5)], [(10.5, 14), (21, 3)]],
    "search": [arc(10.5, 10.5, 6.8), [(15.5, 15.5), (21, 21)]],
    "globe": [
        arc(12, 12, 9),
        [(3, 12), (21, 12)],
        [
            (12 + math.cos(i / 16 * math.pi) * 4, 12 + math.sin(i / 16 * math.pi) * 9)
            for i in range(33)
        ],
    ],
    "calendar": [box(4, 5.5, 20, 20), [(4, 10), (20, 10)], [(8, 3), (8, 7)], [(16, 3), (16, 7)]],
    "pointer": [
        [(6, 3), (6, 18.5), (10, 15), (12.8, 21), (15.4, 19.8), (12.7, 14), (18, 13.6), (6, 3)]
    ],
    "pen": [
        [(4, 20), (5, 15.5), (16, 4.5), (19.5, 8), (8.5, 19), (4, 20)],
        [(13.5, 7), (17, 10.5)],
    ],
    "speaker": [
        [(3.5, 9.5), (7.5, 9.5), (12.5, 5), (12.5, 19), (7.5, 14.5), (3.5, 14.5), (3.5, 9.5)],
        arc(12.5, 12, 4.2, -0.14, 0.14),
        arc(12.5, 12, 8, -0.14, 0.14),
    ],
    "chart": [[(3, 3), (3, 21), (21, 21)], [(6, 16.5), (10.5, 10.5), (14, 14), (20.5, 5.5)]],
    "code": [
        [(8, 6.5), (2.5, 12), (8, 17.5)],
        [(16, 6.5), (21.5, 12), (16, 17.5)],
        [(13.6, 4), (10.4, 20)],
    ],
    "bookmark": [[(6.5, 3), (17.5, 3), (17.5, 21), (12, 16.3), (6.5, 21), (6.5, 3)]],
    "waves": [arc(12, 19, r, 0.625, 0.875) for r in (4.5, 9.0, 13.5)] + [arc(12, 19, 0.8)],
    "camera": [
        box(3, 7.5, 21, 19),
        [(7.5, 7.5), (9, 5), (15, 5), (16.5, 7.5)],
        arc(12, 13, 3.6),
    ],
    "undo": [
        [(9, 4.5), (4, 9.5), (9, 14.5)],
        [(4, 9.5), (14, 9.5), *arc(14, 14.5, 5, -0.25, 0.25), (9, 19.5)],
    ],
}

# What each tool looks like while it works. A tool that is not here keeps the three orbits, which
# is also right for anything without an obvious picture.
_TOOLS: dict[str, str] = {
    "mail": "send_email write_email reply_email read_email read_mail save_email_address",
    "clock": "set_timer set_reminder list_reminders cancel_reminder tell_time focus_start "
    "focus_end focus_status schedule_app",
    "bell": "read_notifications notify_phone",
    "music": "show_lyrics play_spotify play_youtube media_control now_playing video_control",
    "folder": "find_file move_files sort_files make_folder rename_file empty_recycle_bin",
    "file": "open_file read_file get_selected_file read_notes open_notes",
    "mic": "set_microphone start_notes stop_notes meeting_notes hands_free",
    "phone": "call_contact ring_phone hang_up send_to_phone",
    "moon": "lock_screen power keep_awake start_mode end_mode",
    "sun": "weather set_brightness set_theme",
    "screen": "look_at_screen read_screen screenshot",
    "window": "open_app close_app focus_app arrange_window read_window_text open_settings",
    "sheet": "add_sheet_row sheet_chart sheet_highlight sheet_sort sheet_total calculate "
    "calculator_show convert_units",
    "send": "send_whatsapp whatsapp_reply whatsapp_open whatsapp_read whatsapp_learn_names "
    "open_chat",
    "search": "web_search search_here search_site",
    "globe": "open_url browser_open browser_read browser_tab browser_click fetch_page ai_news",
    "calendar": "calendar_events add_event save_event move_event briefing",
    "pointer": "click operate_app work_across_apps drag scroll press_keys set_control",
    "pen": "type_text browser_type take_note rewrite_selection improve_prompt",
    "speaker": "set_volume speak",
    "chart": "crypto_price market_data convert_currency pc_status",
    "code": "claude_ask claude_app claude_chat claude_new claude_open claude_sessions claude_stop "
    "vscode_open git_changes "
    "git_commit git_push docker_list docker_logs docker_run_code docker_start docker_stop "
    "docker_up ssh_connect",
    "clipboard": "clipboard_read clipboard_write clipboard_history clipboard_restore "
    "clipboard_forget",
    "bookmark": "remember recall forget list_memories forget_history",
    "waves": "set_wireless",
    "camera": "take_photo",
    "undo": "undo_files undo_sheet",
}
TOOL_ICONS = {tool: icon for icon, tools in _TOOLS.items() for tool in tools.split()}


def _along(line: Line, count: int) -> list[Point]:
    """`count` points at equal steps along a line, its two ends included."""
    lengths = [math.dist(a, b) for a, b in pairwise(line)]
    total, found, piece, before = sum(lengths), [], 0, 0.0
    for i in range(count):
        want = total * i / max(1, count - 1)
        while piece < len(lengths) - 1 and before + lengths[piece] < want:
            before += lengths[piece]
            piece += 1
        part = (want - before) / (lengths[piece] or 1)
        (x0, y0), (x1, y1) = line[piece], line[piece + 1]
        found.append((x0 + (x1 - x0) * part, y0 + (y1 - y0) * part))
    return found


@lru_cache(maxsize=64)
def points(name: str, count: int) -> tuple[Point, ...]:
    """Where each dot goes, from -1 to 1, the lowest first: the sphere's dots are numbered from
    the bottom up too, so they do not all cross on the way."""
    lines = ICONS[name]
    lengths = [sum(math.dist(a, b) for a, b in pairwise(line)) for line in lines]
    shares = [max(2, round(count * length / sum(lengths))) for length in lengths]
    longest = lengths.index(max(lengths))
    shares[longest] += count - sum(shares)
    placed = [spot for line, some in zip(lines, shares, strict=True) for spot in _along(line, some)]
    half = GRID / 2
    return tuple(sorted(((x / half - 1, y / half - 1) for x, y in placed), key=lambda p: -p[1]))
