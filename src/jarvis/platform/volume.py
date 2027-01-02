"""Master speaker volume through the Windows Core Audio API (pycaw). Call on the COM thread."""

from __future__ import annotations

from typing import Any


def _endpoint() -> Any:
    from pycaw.pycaw import AudioUtilities

    return AudioUtilities.GetSpeakers().EndpointVolume


def output_peak() -> float:
    """How loud the PC's own sound is at this moment, 0 to 1, before the volume setting."""
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    device = AudioUtilities.GetSpeakers()
    raw = getattr(device, "_dev", device)  # newer pycaw wraps the device
    meter = raw.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
    return float(meter.QueryInterface(IAudioMeterInformation).GetPeakValue())


def get_volume() -> tuple[int, bool]:
    """(level 0 to 100, muted) of the default playback device."""
    endpoint = _endpoint()
    return round(endpoint.GetMasterVolumeLevelScalar() * 100), bool(endpoint.GetMute())


def set_volume(level: int | None = None, mute: bool | None = None) -> tuple[int, bool]:
    """Change the level and/or mute state, then return the new (level, muted)."""
    endpoint = _endpoint()
    if level is not None:
        endpoint.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)
    if mute is not None:
        endpoint.SetMute(int(mute), None)
    return round(endpoint.GetMasterVolumeLevelScalar() * 100), bool(endpoint.GetMute())


def _microphones() -> list[Any]:
    """The volume control of every microphone that is connected."""
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.pycaw import AudioUtilities

    found = AudioUtilities.GetAllDevices(EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value)
    return [device.EndpointVolume for device in found]


def microphone_muted() -> bool:
    """Whether Windows has muted the microphone that apps use by default."""
    from pycaw.pycaw import AudioUtilities

    device = AudioUtilities.GetMicrophone()
    if device is None:
        return False
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    raw = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return bool(raw.QueryInterface(IAudioEndpointVolume).GetMute())


def mute_microphones(mute: bool) -> int:
    """Mute all of them, so no app finds another one to listen with. Returns how many."""
    found = _microphones()
    for endpoint in found:
        endpoint.SetMute(int(mute), None)
    return len(found)
