"""Make the key that signs the Android app, once (docs/SIGNING.md).

    uv run python scripts/android_key.py                 in your data folder, outside the repository
    uv run python scripts/android_key.py --folder there  somewhere else

Android installs an update only when the same key signed it, so this file is made once, copied
somewhere safe, and never changed. It is not sent anywhere: you paste it into GitHub's secrets.
"""

from __future__ import annotations

import argparse
import base64
import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID

ALIAS = "jarvis"


def make(folder: Path) -> tuple[Path, Path]:
    """The key file, and the two secrets for GitHub as text. Never over an existing key."""
    store, text = folder / "jarvis-android.p12", folder / "github-secrets.txt"
    if store.exists():
        raise SystemExit(f"There is a key already, and it stays: {store}")
    key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jarvis")])
    now = datetime.now(UTC)
    own = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365 * 30))
        .sign(key, hashes.SHA256())
    )
    password = secrets.token_urlsafe(24)
    folder.mkdir(parents=True, exist_ok=True)
    data = pkcs12.serialize_key_and_certificates(
        ALIAS.encode(), key, own, None, BestAvailableEncryption(password.encode())
    )
    store.write_bytes(data)
    text.write_text(
        f"ANDROID_KEY\n{base64.b64encode(data).decode()}\n\nANDROID_KEY_PASSWORD\n{password}\n",
        encoding="utf-8",
    )
    return store, text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path)
    asked = parser.parse_args().folder
    folder = asked or Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "android-key"
    store, text = make(folder)
    print(f"Your key:     {store}")
    print(f"For GitHub:   {text}")
    print("In the repository's settings, Secrets and variables, Actions: add the two secrets from")
    print("that text, and the variable ANDROID_SIGNED with the value yes. Then copy both files to")
    print("a safe place that is not this PC. Who has them can sign apps as you.")


if __name__ == "__main__":
    main()
