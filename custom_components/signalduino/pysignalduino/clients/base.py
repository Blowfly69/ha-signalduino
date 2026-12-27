"""Common data structures for the logical (client) decoders.

In FHEM the physical module 00_SIGNALduino demodulates a radio message into a
"dmsg" (e.g. ``W33#...`` or ``s5C0A1E...``) and *dispatches* it to a logical
module (SD_WS, SD_WS07, Hideki, IT, SD_UT ...).  This package contains Python
ports of those logical modules.

Every decoder is a function ``decode(dmsg, ctx) -> list[DecodedDevice]`` that
is registered for one FHEM client module name with ``@register("SD_WS")``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

# Normalised reading keys used by the Home Assistant platforms.  Decoders may
# return additional keys - they are exposed as generic sensors / attributes.
#
#   temperature      float  degC
#   temperature_2    float  degC (second probe, e.g. BBQ / pool)
#   humidity         float  %
#   dewpoint         float  degC
#   battery          str    "ok" | "low"
#   battery_voltage  float  V
#   channel          int
#   rain             float  mm (total counter as sent by the sensor)
#   rain_rate        float  mm/h
#   wind_speed       float  m/s
#   wind_gust        float  m/s
#   wind_direction   float  degree
#   pressure         float  hPa
#   uv               float  index
#   brightness       float  lux
#   lightning_distance float km
#   lightning_count  int
#   moisture         float  %
#   state            str    switch / contact / motion state ("on", "off", "open", "closed", "motion", "alarm" ...)
#   button           str    pressed button / command
#   transmission     str    "manual" | "auto" etc.
#   rssi             float  dBm (filled in by the core)


@dataclass
class DispatchContext:
    """Information the physical module hands over to a logical module."""

    protocol_id: str
    rmsg: str = ""
    rssi: float | None = None
    freq_afc: int | None = None
    longids: bool = False


@dataclass
class DecodedDevice:
    """Result of a logical module decode.

    ``device_id`` must be stable for the same physical device and mirror the
    FHEM device definition (DEF / name) where possible, e.g. ``SD_WS07_TH_1``,
    ``Hideki_30_1``, ``IT_00FF00F0FF`` or ``SD_UT_Unitec_47031_A``.
    """

    module: str
    device_id: str
    model: str
    readings: dict[str, Any] = field(default_factory=dict)
    protocol_id: str = ""
    dmsg: str = ""
    # Commands that can be sent back to this device (switches / remotes):
    # {"on": "P3#is0F0F0FFFF0FF#R6", "off": "..."} using the FHEM sendMsg
    # syntax or ready-made raw firmware strings starting with "SR;"/"SM;"/"SN;".
    commands: dict[str, str] = field(default_factory=dict)
    # Event name for momentary devices (remote buttons, door bells ...)
    event: str | None = None


DecoderFunc = Callable[[str, DispatchContext], list[DecodedDevice]]

DECODERS: dict[str, DecoderFunc] = {}


def register(*modules: str) -> Callable[[DecoderFunc], DecoderFunc]:
    def wrap(func: DecoderFunc) -> DecoderFunc:
        for module in modules:
            DECODERS[module] = func
        return func

    return wrap
