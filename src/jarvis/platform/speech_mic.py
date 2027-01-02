"""The microphone the way Windows gives it to a speech program: without the sound that the PC
itself is playing (ADR-177).

Windows runs effects on a microphone, and which ones depends on what the stream says it is for.
For speech, most laptops and headsets take the echo of the speakers out. Windows also says whether
they do on this one, and only then is this microphone of any use here.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import POINTER, Structure, byref, c_int, c_longlong, c_uint32, c_uint64, c_ushort
from typing import Any, ClassVar

import numpy as np

from jarvis.platform.com import com_thread
from jarvis.voice.audio import FRAME_SAMPLES, SAMPLE_RATE, Audio

log = logging.getLogger(__name__)

CAPTURE, CONSOLE, WORKING = 1, 0, 1  # a microphone, for everyday use, that is plugged in
SPEECH = 9  # AudioCategory_Speech
CONVERT = 0x80000000 | 0x08000000  # let Windows bring it to our rate, and do it well
BUFFER = 2_000_000  # 200 ms, in steps of 100 ns
SILENT = 0x2
LOOK_S = 0.02
TAKES_ECHO_OUT = "{6F64ADBE-8211-11E2-8C70-2C27D7F001FA}"


def _interfaces() -> Any:
    """What Windows offers for this, as comtypes wants it. Only when it is needed: comtypes takes
    a moment to load."""
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class Format(Structure):
        _pack_ = 1
        _fields_ = [
            ("tag", c_ushort), ("channels", c_ushort), ("rate", c_uint32), ("per_s", c_uint32),
            ("align", c_ushort), ("bits", c_ushort), ("extra", c_ushort),
        ]  # fmt: skip

    class Purpose(Structure):
        _fields_ = [
            ("size", c_uint32), ("offload", c_int), ("category", c_int), ("options", c_int),
        ]  # fmt: skip

    class Effect(Structure):
        _fields_ = [("id", GUID), ("can_set", c_int), ("on", c_int)]

    def method(name: str, *args: Any) -> Any:
        return COMMETHOD([], HRESULT, name, *args)

    class Client(IUnknown):  # type: ignore[misc]
        _iid_ = GUID("{726778CD-F60A-4EDA-82DE-E47610CD78AA}")  # IAudioClient2
        _methods_: ClassVar = [
            method(
                "Initialize",
                (["in"], c_int, "mode"),
                (["in"], c_uint32, "flags"),
                (["in"], c_longlong, "buffer"),
                (["in"], c_longlong, "period"),
                (["in"], POINTER(Format), "format"),
                (["in"], ctypes.c_void_p, "session"),
            ),
            *map(method, ("GetBufferSize", "GetStreamLatency", "GetCurrentPadding")),
            *map(method, ("IsFormatSupported", "GetMixFormat", "GetDevicePeriod")),
            *map(method, ("Start", "Stop", "Reset", "SetEventHandle")),
            method(
                "GetService",
                (["in"], POINTER(GUID), "iid"),
                (["out"], POINTER(ctypes.c_void_p), "service"),
            ),
            method("IsOffloadCapable"),
            method("SetClientProperties", (["in"], POINTER(Purpose), "purpose")),
        ]

    class Effects(IUnknown):  # type: ignore[misc]
        _iid_ = GUID("{4460B3AE-4B44-4527-8676-7548A8ACD260}")  # IAudioEffectsManager
        _methods_: ClassVar = [
            *map(method, ("Register", "Unregister")),
            method(
                "GetAudioEffects",
                (["out"], POINTER(POINTER(Effect)), "effects"),
                (["out"], POINTER(c_uint32), "count"),
            ),
        ]

    class Recorder(IUnknown):  # type: ignore[misc]
        _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")  # IAudioCaptureClient
        _methods_: ClassVar = [
            method(
                "GetBuffer",
                (["out"], POINTER(ctypes.c_void_p), "data"),
                (["out"], POINTER(c_uint32), "count"),
                (["out"], POINTER(c_uint32), "flags"),
                (["out"], POINTER(c_uint64), "at"),
                (["out"], POINTER(c_uint64), "clock"),
            ),
            method("ReleaseBuffer", (["in"], c_uint32, "count")),
            method("GetNextPacketSize", (["out"], POINTER(c_uint32), "count")),
        ]

    return Format, Purpose, Client, Effects, Recorder


def _microphone(name: str | None) -> Any:
    """The microphone Jarvis listens to: the one Windows uses, or one by a part of its name."""
    import comtypes
    from pycaw.constants import CLSID_MMDeviceEnumerator
    from pycaw.pycaw import AudioUtilities, IMMDeviceEnumerator

    devices = comtypes.CoCreateInstance(
        CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
    )
    if name is None:
        return devices.GetDefaultAudioEndpoint(CAPTURE, CONSOLE)
    found = devices.EnumAudioEndpoints(CAPTURE, WORKING)
    for at in range(found.GetCount()):
        device = found.Item(at)
        if name.casefold() in str(AudioUtilities.CreateDevice(device).FriendlyName).casefold():
            return device
    raise LookupError("That microphone is not there.")


def _open(name: str | None) -> tuple[Any, Any] | None:
    """The stream and what reads it, not running yet. None when the echo would stay in."""
    import comtypes

    Format, Purpose, Client, Effects, Recorder = _interfaces()
    microphone = _microphone(name)
    client = microphone.Activate(Client._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(Client)
    client.SetClientProperties(byref(Purpose(ctypes.sizeof(Purpose), 0, SPEECH, 0)))
    form = Format(1, 1, SAMPLE_RATE, 2 * SAMPLE_RATE, 2, 16, 0)
    client.Initialize(0, CONVERT, BUFFER, 0, byref(form), None)

    def service(kind: Any) -> Any:
        return ctypes.cast(client.GetService(byref(kind._iid_)), POINTER(kind))

    effects, count = service(Effects).GetAudioEffects()
    on = {str(effects[at].id).upper() for at in range(count) if effects[at].on}
    ctypes.windll.ole32.CoTaskMemFree(effects)
    return (client, service(Recorder)) if TAKES_ECHO_OUT in on else None


def record(name: str | None, stop: threading.Event, give: Callable[[Audio], None]) -> bool:
    """Blocking: 80 ms at a time until `stop`. False when Windows leaves the echo in, or has no
    such microphone; then nothing was recorded."""
    with com_thread():
        opened = _open(name)
        if opened is None:
            return False
        client, reader = opened
        rest = np.zeros(0, np.int16)
        client.Start()
        try:
            while not stop.is_set():
                while reader.GetNextPacketSize():
                    data, count, flags, _, _ = reader.GetBuffer()
                    piece = np.zeros(count, np.int16)
                    if not flags & SILENT:
                        ctypes.memmove(piece.ctypes.data, data, 2 * count)
                    reader.ReleaseBuffer(count)
                    rest = np.concatenate([rest, piece])
                while len(rest) >= FRAME_SAMPLES:
                    give(rest[:FRAME_SAMPLES])
                    rest = rest[FRAME_SAMPLES:]
                time.sleep(LOOK_S)
        finally:
            client.Stop()
    return True
