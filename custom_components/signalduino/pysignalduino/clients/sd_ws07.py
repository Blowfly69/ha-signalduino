"""Decoder for FHEM module 14_SD_WS07 (Nexus / Eurochron / FreeTec / Auriol AFW 2 A1 / Hama / Mebus).

Ported from RFFHEM ``FHEM/14_SD_WS07.pm``.

Message format (36 or 40 bits = 9 or 10 hex nibbles after ``P7#``):
  [id0][id1][flags][temp0][temp1][temp2][const][humi0][humi1]([pad])

- ``id``: 8-bit random sensor ID (changes on battery replacement)
- ``flags``: 4 bits ``B C C C`` (const=0xF) or ``B S C C`` (const=0xA, Auriol AFW 2 A1)
  - ``B``: battery (1 = ok, 0 = low)
  - ``S``: sendmode (1 = manual, 0 = auto) when const == 0xA
  - ``C``: channel (0-based, +1 -> 1..8 or 1..4)
- ``temp``: 12-bit signed two's complement, scaled by 10 (plausible -25.6..70.0 degC)
- ``const``: 0xF (1111) or 0xA (1010)
- ``humi``: 8-bit humidity (0 = temperature-only sensor ``SD_WS07_T``, 1..100 = ``SD_WS07_TH``)
"""

from __future__ import annotations

import re
from typing import Any

from ..protocols import hex_str_to_bin_str
from .base import DecodedDevice, DispatchContext, register

_MATCH_RE = re.compile(r"^P7#([A-Fa-f0-9]{6}[AFaf][A-Fa-f0-9]{2,3})")


@register("SD_WS07")
def decode(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Decode a SIGNALduino ``P7#...`` message for SD_WS07 weather sensors."""
    match = _MATCH_RE.match(dmsg)
    if not match:
        return []

    raw_data = match.group(1)
    try:
        bit_data = hex_str_to_bin_str(raw_data)
        if len(bit_data) < 36:
            return []

        sensor_id = raw_data[0:2]
        battery = "ok" if bit_data[8] == "1" else "low"
        transmission: str | None = None

        if bit_data[24:28] == "1010":
            transmission = "manual" if bit_data[9] == "1" else "auto"
            channel = int(bit_data[10:12], 2) + 1
        else:
            channel = int(bit_data[9:12], 2) + 1

        temp_raw = int(bit_data[12:24], 2)
        humidity = int(bit_data[28:36], 2)
    except (ValueError, IndexError):
        return []

    model_suffix = "T" if humidity == 0 else "TH"
    model = f"SD_WS07_{model_suffix}"

    # Plausibility checks matching 14_SD_WS07.pm
    if model != "SD_WS07_T" and (humidity > 100 or humidity < 0):
        return []

    if 700 < temp_raw < 3840:
        return []
    if temp_raw >= 3840:
        temp_raw -= 4096
    temperature = temp_raw / 10.0

    if ctx.longids:
        device_id = f"{model}_{sensor_id}{channel}"
    else:
        device_id = f"{model}_{channel}"

    readings: dict[str, Any] = {
        "temperature": temperature,
        "battery": battery,
        "channel": channel,
    }
    if model_suffix == "TH":
        readings["humidity"] = humidity
    if transmission is not None:
        readings["transmission"] = transmission

    return [
        DecodedDevice(
            module="SD_WS07",
            device_id=device_id,
            model=model,
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
        )
    ]
