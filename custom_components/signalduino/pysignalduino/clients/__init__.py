"""Logical decoders (ports of the FHEM client modules)."""

from __future__ import annotations

import importlib
import logging

from .base import DECODERS, DecodedDevice, DispatchContext, register

_LOGGER = logging.getLogger(__name__)

_MODULES = (
    "sd_ws",
    "sd_ws07",
    "hideki",
    "it",
    "sd_ut",
    "cul_tcm97001",
)

for _mod in _MODULES:
    try:
        importlib.import_module(f"{__name__}.{_mod}")
    except ModuleNotFoundError as err:  # pragma: no cover - optional decoder
        if err.name != f"{__name__}.{_mod}":
            raise
        _LOGGER.debug("decoder %s not available", _mod)

__all__ = ["DECODERS", "DecodedDevice", "DispatchContext", "register", "decode"]


def decode(clientmodule: str | None, dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Run the logical module for ``clientmodule`` (empty list if unknown)."""
    if not clientmodule:
        return []
    func = DECODERS.get(clientmodule)
    if func is None:
        return []
    try:
        return func(dmsg, ctx)
    except Exception:  # noqa: BLE001 - never let one bad radio message kill the reader
        _LOGGER.exception("decoder %s failed for %s", clientmodule, dmsg)
        return []
