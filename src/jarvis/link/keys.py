"""Who may come in: the PC's own certificate, the one-time code in the QR code, and the phones
that used one (ADR-184).

The phone learns the certificate's fingerprint from your screen. So it knows this PC again in any
network, and nobody in between can pretend to be it. The PC knows a phone by its token, and keeps
only the token's hash.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from base64 import urlsafe_b64encode
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from jarvis.storage.repositories import Preferences, utc_now

log = logging.getLogger(__name__)

PHONES = "link.phones"
CODE_S = 300.0  # how long the QR code on the screen is good for
NAME_CHARS = 40


@dataclass(frozen=True)
class Certificate:
    file: Path
    key: Path
    pin: str  # SHA-256 of the certificate, as the QR code carries it


def certificate(folder: Path) -> Certificate:
    """This PC's own, made once. Only your Windows account can read the data folder."""
    file, key_file = folder / "link.crt", folder / "link.key"
    if not (file.exists() and key_file.exists() and _belong(file, key_file)):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jarvis")])
        now = datetime.now(UTC)
        made = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=365 * 20))
            .sign(key, hashes.SHA256())
        )
        folder.mkdir(parents=True, exist_ok=True)
        key_file.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        file.write_bytes(made.public_bytes(serialization.Encoding.PEM))
    der = x509.load_pem_x509_certificate(file.read_bytes()).public_bytes(serialization.Encoding.DER)
    pin = urlsafe_b64encode(hashlib.sha256(der).digest()).decode().rstrip("=")
    return Certificate(file, key_file, pin)


def _belong(file: Path, key_file: Path) -> bool:
    """Both can be read and are a pair. After a power cut one may be half written, and then no
    phone could come in, without a word about it."""
    try:
        shown = x509.load_pem_x509_certificate(file.read_bytes()).public_key()
        own = serialization.load_pem_private_key(key_file.read_bytes(), None).public_key()
        return shown == own
    except (ValueError, TypeError, UnsupportedAlgorithm):
        pass
    log.warning("The certificate for phones was damaged. Linked phones need the code once more.")
    return False


@dataclass(frozen=True)
class Phone:
    id: str
    name: str
    token_hash: str
    since: str


class Phones:
    """The paired ones, in the settings database."""

    def __init__(self, prefs: Preferences) -> None:
        self._prefs = prefs
        self.seen: dict[str, str] = {}  # id to when it last asked something, since the start

    def all(self) -> list[Phone]:
        return [Phone(**one) for one in self._prefs.get(PHONES, [])]

    def add(self, name: str) -> tuple[Phone, str]:
        token = secrets.token_urlsafe(32)
        clean = " ".join("".join(c for c in name if c.isprintable()).split())[:NAME_CHARS]
        phone = Phone(secrets.token_hex(4), clean or "Phone", _hash(token), utc_now())
        self._save([*self.all(), phone])
        return phone, token

    def remove(self, phone_id: str) -> bool:
        rest = [one for one in self.all() if one.id != phone_id]
        if len(rest) == len(self.all()):
            return False
        self._save(rest)
        return True

    def whose(self, token: str) -> Phone | None:
        sent = _hash(token)
        for phone in self.all():
            if hmac.compare_digest(phone.token_hash, sent):
                self.seen[phone.id] = utc_now()
                return phone
        return None

    def _save(self, phones: list[Phone]) -> None:
        self._prefs.set(PHONES, [asdict(one) for one in phones])


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Invitation:
    """What the QR code says. Good for one phone, and for five minutes. Nobody guesses 128 bits, and
    a limit on wrong tries would only let a stranger in the same Wi-Fi spoil it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._code = secrets.token_urlsafe(16)
        self._until = clock() + CODE_S

    @property
    def seconds(self) -> int:
        """How long it is still good for."""
        return 0 if not self._code else max(0, round(self._until - self._clock()))

    def accept(self, code: str) -> bool:
        if not self.seconds or not hmac.compare_digest(
            self._code.encode(), code.encode(errors="replace")
        ):
            return False
        self._code = ""
        return True

    def link(self, pc: str, hosts: list[str], port: int, pin: str) -> str:
        """`jarvis://link?...`, which the app on the phone understands."""
        said = {"n": pc, "a": ",".join(hosts), "p": port, "k": pin, "c": self._code}
        return f"jarvis://link?{urlencode(said, safe=',')}"
