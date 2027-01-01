"""Bluetooth and Wi-Fi on or off, as the switches in Windows' quick settings do (Phase 59)."""

from __future__ import annotations

from typing import Any, Literal

Kind = Literal["wifi", "bluetooth"]


class RadioError(Exception):
    """Something to tell the user."""


async def _radios(kind: Kind) -> list[Any]:
    from winrt.windows.devices.radios import Radio, RadioKind

    wanted = RadioKind.WI_FI if kind == "wifi" else RadioKind.BLUETOOTH
    return [radio for radio in await Radio.get_radios_async() if radio.kind == wanted]


async def is_on(kind: Kind) -> bool | None:
    """None when the PC has none."""
    from winrt.windows.devices.radios import RadioState

    found = await _radios(kind)
    return any(radio.state == RadioState.ON for radio in found) if found else None


async def switch(kind: Kind, on: bool) -> None:
    from winrt.windows.devices.radios import Radio, RadioAccessStatus, RadioState

    if await Radio.request_access_async() != RadioAccessStatus.ALLOWED:
        raise RadioError("Windows does not let apps switch that (Settings, Privacy, Radios).")
    found = await _radios(kind)
    if not found:
        raise RadioError("This PC has none.")
    for radio in found:
        status = await radio.set_state_async(RadioState.ON if on else RadioState.OFF)
        if status != RadioAccessStatus.ALLOWED:
            raise RadioError("Windows refused. Is the PC in airplane mode?")
