"""Who signed a program that came from the internet, before it is started."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

# The path goes in beside the command and not inside it, where a space or a quote would count.
_ASK = (
    "$s = Get-AuthenticodeSignature -LiteralPath $env:JARVIS_FILE; "
    "$s.Status; $s.SignerCertificate.Subject"
)


def signer(file: Path) -> str:
    """The organisation in a signature that Windows finds valid, or ""."""
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # Started from PowerShell 7, Jarvis has that one's module path, and with it the PowerShell of
    # Windows cannot load its own command. Without the variable it takes its own folders.
    ours = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    answer = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _ASK],
        env={**ours, "JARVIS_FILE": str(file)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=hidden,
        timeout=120,
        check=False,
    )
    lines = answer.stdout.splitlines()
    if len(lines) < 2 or lines[0].strip() != "Valid":
        said = " ".join((answer.stdout + answer.stderr).split())[:300]
        log.warning("Windows does not vouch for %s: %s", file.name, said)
        return ""
    return _organisation(lines[1])


def _organisation(subject: str) -> str:
    """O= from "CN=..., O=\\"Ollama, Inc.\\", L=..."."""
    at = f", {subject}".find(", O=")
    if at < 0:
        return ""
    rest = subject[at + 2 :]
    return rest[1:].split('"', 1)[0] if rest.startswith('"') else rest.split(",", 1)[0].strip()


def signed_by(file: Path, organisation: str) -> bool:
    return signer(file) == organisation
