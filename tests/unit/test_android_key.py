"""The key for the Android app (docs/SIGNING.md)."""

from __future__ import annotations

import base64
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from cryptography.hazmat.primitives.serialization import pkcs12


@pytest.fixture(scope="module")
def script() -> ModuleType:
    path = Path(__file__).parents[2] / "scripts" / "android_key.py"
    spec = importlib.util.spec_from_file_location("android_key", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_secrets_open_the_key(script: ModuleType, tmp_path: Path) -> None:
    store, text = script.make(tmp_path / "key")
    _, key, _, _, password = text.read_text(encoding="utf-8").splitlines()
    assert base64.b64decode(key) == store.read_bytes()
    found = pkcs12.load_pkcs12(store.read_bytes(), password.encode())
    assert found.cert is not None
    assert found.cert.friendly_name == b"jarvis"


def test_a_key_is_never_replaced(script: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "jarvis-android.p12").write_bytes(b"the real one")
    with pytest.raises(SystemExit, match="it stays"):
        script.make(tmp_path)
    assert (tmp_path / "jarvis-android.p12").read_bytes() == b"the real one"
