"""Terminal channel: renders agent events and answers confirmations and questions by keyboard."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Sequence
from typing import Any

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import (
    Announcement,
    AssistantMessage,
    Event,
    GuideChanged,
    ModelReplied,
    ReadAloud,
    ReminderDue,
    TasksChanged,
    ToolCallFinished,
    ToolCallStarted,
    TranscriptHeard,
    TurnFinished,
    VoiceStateChanged,
)
from jarvis.core.plain_text import printable

_YES = {"y", "yes"}
_STATE_LABELS = {
    "listening": "[bold yellow]listening[/bold yellow]",
    "awaiting_answer": "[bold yellow]waiting for your answer[/bold yellow]",
    "transcribing": "[dim]transcribing[/dim]",
}


def safe(text: str) -> str:
    """Text from anywhere, printed as it is: no markup, and no codes that steer the terminal."""
    return escape(printable(text))


async def read_line() -> str:
    """Read a line without blocking the event loop, so Ctrl+C and timeouts still work."""
    if sys.platform != "win32" or not sys.stdin.isatty():
        line: str = await asyncio.to_thread(sys.stdin.readline)
        if not line:
            raise EOFError
        return line.rstrip("\r\n")

    import msvcrt

    chars: list[str] = []
    while True:
        while msvcrt.kbhit():
            char = msvcrt.getwch()
            if char in ("\r", "\n"):
                sys.stdout.write("\n")
                sys.stdout.flush()
                return "".join(chars)
            if char in ("\x00", "\xe0"):  # arrow and function keys come as two characters
                msvcrt.getwch()
            elif char == "\x08":
                if chars:
                    chars.pop()
                    sys.stdout.write("\b \b")
            else:
                chars.append(char)
                sys.stdout.write(char)
            sys.stdout.flush()
        await asyncio.sleep(0.03)


class ConsoleChannel:
    name = "cli"

    def __init__(self, console: Console) -> None:
        self._console = console

    async def confirm(self, request: ConfirmationRequest) -> bool:
        body = f"[bold]{safe(request.summary)}[/bold]"
        if request.reason:
            body += f"\n[dim]{safe(request.reason)}[/dim]"
        if request.final:
            body += f"\n[red]{safe(request.final)}[/red]"
        self._console.print(Panel(body, title="Confirm", border_style="yellow", expand=False))
        self._console.print(
            f"[yellow]Allow? y/N ({request.timeout_s:.0f}s to answer)[/yellow] ", end=""
        )
        answer = await self._read()
        return answer.strip().casefold() in _YES

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        self._console.print(f"[bold magenta]jarvis asks[/bold magenta] {safe(question)}")
        for number, option in enumerate(options or [], start=1):
            self._console.print(f"  {number}. {safe(option)}")
        self._console.print("[magenta]>[/magenta] ", end="")
        answer = (await self._read()).strip()
        if options and answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]
        return answer

    async def _read(self) -> str:
        try:
            return await read_line()
        except EOFError:
            return ""  # input closed: no answer, which means no
        except asyncio.CancelledError:
            self._console.print()  # another channel (voice) answered first; end the prompt line
            raise


class ConsoleRenderer:
    """Prints the live tool log and replies."""

    def __init__(self, console: Console, *, verbose: bool = False) -> None:
        self._console = console
        self._verbose = verbose

    def __call__(self, event: Event) -> None:
        console = self._console
        match event:
            case ModelReplied(model=model, latency_ms=ms, tool_calls=calls):
                detail = f", {calls} tool call(s)" if calls else ""
                console.print(f"  [dim]{safe(model)} {ms / 1000:.1f}s{detail}[/dim]")
            case ToolCallStarted(tool=tool, args=args, risk=risk):
                console.print(
                    f"  [cyan]>[/cyan] [bold]{safe(tool)}[/bold]({safe(_short_args(args))})"
                    f" [dim]{risk}[/dim]"
                )
            case ToolCallFinished(ok=ok, summary=summary, decision=decision, duration_ms=ms):
                mark = "[green]ok[/green]" if ok else "[red]x[/red]"
                console.print(f"    {mark} {safe(summary)} [dim]{decision}, {ms} ms[/dim]")
            case AssistantMessage(text=text, about=about):
                which = f"[dim]about {safe(about)}:[/dim] " if about else ""
                console.print(f"[bold green]jarvis[/bold green] > {which}{safe(text)}")
            case TasksChanged(tasks=tasks) if tasks:
                names = "; ".join(task.name for task in tasks)
                console.print(f"  [dim]in the background: {safe(names)}[/dim]")
            case ReminderDue(text=text):
                console.print(f"\n[bold magenta]reminder[/bold magenta] > {safe(text)}")
            case Announcement(text=text):
                console.print(f"\n[bold green]jarvis[/bold green] > {safe(text)}")
            case ReadAloud(text=text, at=at, of=of) if text:
                console.print(f"\n[bold]Say this, {at} of {of}:[/bold] {safe(text)}")
            case GuideChanged(text=text, at=at, of=of, how=how) if text:
                words = safe(f'{how} "{text}"')
                console.print(f"\n[bold]Try this, {at} of {of}:[/bold] {words}")
            case TurnFinished(status=status, latency_ms=ms, timings=timings) if self._verbose:
                detail = f" {timings}" if timings else ""
                console.print(f"  [dim]turn {status} in {ms / 1000:.1f}s{detail}[/dim]")
            case TranscriptHeard(text=text, stt_ms=stt_ms):
                console.print(
                    f"[bold cyan]you[/bold cyan] [dim](voice)[/dim] > {safe(text)} "
                    f"[dim]heard in {stt_ms / 1000:.1f}s[/dim]"
                )
            case VoiceStateChanged(state=state, detail=detail) if state in _STATE_LABELS:
                suffix = f" [dim]({safe(detail)})[/dim]" if detail else ""
                console.print(f"  {_STATE_LABELS[state]}{suffix}")
            case _:
                pass


def _short_args(args: dict[str, Any], limit: int = 80) -> str:
    text = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in args.items())
    return text if len(text) <= limit else text[: limit - 3] + "..."
