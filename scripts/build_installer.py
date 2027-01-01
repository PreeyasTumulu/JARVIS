"""Build JarvisSetup-<version>.exe (ADR-181). Needs Inno Setup 6, which GitHub's Windows has.

    uv run python scripts/build_installer.py --out build

What goes in: the tracked files Jarvis runs from, a pinned uv, four Microsoft runtime files, and
the icon. What does not: Python and the packages, which uv fetches on the PC itself.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from jarvis import __version__
from jarvis.tray import icon_image

ROOT = Path(__file__).resolve().parents[1]
UV = "0.14.0"
UV_URL = f"https://github.com/astral-sh/uv/releases/download/{UV}/uv-x86_64-pc-windows-msvc.zip"
UV_SHA256 = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"
TRACKED = [
    "src", "config", "pyproject.toml", "uv.lock", ".python-version", "README.md", "LICENSE",
    ".env.example",
]  # fmt: skip
RUNTIME = ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll")
INNO = Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")
SIZES = [16, 24, 32, 48, 64, 128, 256]


def tracked(folder: Path) -> None:
    """Only what git knows: nobody's local settings or keys can slip in."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", *TRACKED], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    for name in filter(None, listed.split("\0")):
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)


def uv(folder: Path) -> None:
    with urllib.request.urlopen(UV_URL, timeout=120) as answer:
        data = answer.read()
    if (found := hashlib.sha256(data).hexdigest()) != UV_SHA256:
        sys.exit(f"uv {UV} is not the pinned file: {found}")
    folder.mkdir()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extract("uv.exe", folder)


def runtime(folder: Path) -> None:
    """Microsoft's C++ runtime, from the folder Visual Studio keeps for passing it on."""
    found = sorted(
        Path(r"C:\Program Files\Microsoft Visual Studio").glob(
            "*/*/VC/Redist/MSVC/*/x64/Microsoft.VC*.CRT"
        )
    )
    if not found:
        sys.exit("No C++ runtime to pass on: this needs Visual Studio or its build tools")
    folder.mkdir()
    for name in RUNTIME:
        shutil.copyfile(found[-1] / name, folder / name)


def build(out: Path, version: str) -> Path:
    payload = out / "payload"
    shutil.rmtree(payload, ignore_errors=True)
    payload.mkdir(parents=True)
    tracked(payload)
    uv(payload / "bin")
    runtime(payload / "crt")
    shutil.copyfile(ROOT / "packaging" / "packages.cmd", payload / "packages.cmd")
    image = icon_image("idle").resize((256, 256))
    image.save(payload / "jarvis.ico", sizes=[(size, size) for size in SIZES])
    subprocess.run(
        [
            str(INNO),
            "/Qp",
            f"/DVersion={version}",
            f"/DPayload={payload}",
            f"/DOut={out}",
            str(ROOT / "packaging" / "jarvis.iss"),
        ],
        check=True,
    )
    return out / f"JarvisSetup-{version}.exe"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--out", type=Path, default=ROOT / "build")
    parser.add_argument("--version", default=__version__, help="only for trying an update")
    args = parser.parse_args()
    file = build(args.out.resolve(), args.version)
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    print(f"{file} {file.stat().st_size / 1e6:.0f} MB sha256 {digest}")


if __name__ == "__main__":
    main()
