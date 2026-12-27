"""Access layer for the SIGNALduino protocol table.

Python port of the object part of FHEM::Devices::SIGNALduino::SD_Protocols
(getKeys / getProperty / checkProperty / LengthInRange / binStr2hexStr /
setDefaults).
"""

from __future__ import annotations

import copy
import re
from typing import Any, Iterable

from .protocol_data import PROTOCOLS, VERSION

_MISSING = object()


def _id_sort_key(pid: str) -> float:
    """Perl sorts the id lists numerically ({$a <=> $b})."""
    try:
        return float(pid)
    except ValueError:
        return float("inf")


def bin_str_to_hex_str(bits: str) -> str | None:
    """binStr2hexStr: '0001' -> '1', '000100' -> '04'."""
    if not bits or re.fullmatch(r"[01]+", bits) is None:
        return None
    digits = (len(bits) + 3) // 4
    return format(int(bits, 2), "X").zfill(digits)


def hex_str_to_bin_str(hex_str: str) -> str:
    """unpack('B*', pack('H*', $hex)) for an even/odd length hex string."""
    return "".join(format(int(c, 16), "04b") for c in hex_str)


def perl_regex(value: Any) -> str | None:
    """Return a Python regex pattern string for a protocol regex property."""
    if value is None:
        return None
    if isinstance(value, dict) and "__regex__" in value:
        return value["__regex__"]
    return str(value)


class ProtocolStore:
    """Holds a (copy of the) protocol hash."""

    def __init__(self, protocols: dict[str, dict] | None = None) -> None:
        self._protocols: dict[str, dict] = copy.deepcopy(protocols or PROTOCOLS)
        self.version = VERSION
        self.set_defaults()

    # -- basic access -------------------------------------------------------
    def keys(self) -> list[str]:
        return list(self._protocols)

    def exists(self, pid: str) -> bool:
        return str(pid) in self._protocols

    def protocol(self, pid: str) -> dict:
        return self._protocols[str(pid)]

    def get(self, pid: str, prop: str, default: Any = None) -> Any:
        """getProperty (returns default/None when not present)."""
        proto = self._protocols.get(str(pid))
        if proto is None:
            return default
        return proto.get(prop, default)

    def check(self, pid: str, prop: str, default: Any = None) -> Any:
        """checkProperty: value if defined, otherwise default."""
        value = self.get(pid, prop, None)
        return default if value is None else value

    def num(self, pid: str, prop: str, default: float | None = None) -> float | None:
        value = self.check(pid, prop, default)
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def method_name(self, pid: str, prop: str) -> str | None:
        value = self.get(pid, prop)
        if isinstance(value, dict):
            return value.get("__method__")
        if isinstance(value, str):
            return value.split("::")[-1].lstrip("\\&")
        return None

    # -- SD_Protocols helpers ------------------------------------------------
    def set_defaults(self) -> None:
        for pid, proto in self._protocols.items():
            fmt = proto.get("format")
            if fmt is not None and (fmt == "manchester" or "FSK" in str(fmt)):
                if proto.get("method") is None and fmt == "manchester":
                    proto["method"] = {"__method__": "MCRAW"}
            elif proto.get("sync") is not None:
                pass
            elif proto.get("clockabs") is not None:
                if proto.get("length_min") is None:
                    proto["length_min"] = 8

    def length_in_range(self, pid: str, length: int) -> tuple[bool, str]:
        if not self.exists(pid):
            return False, "protocol does not exists"
        if length < self.num(pid, "length_min", -1):
            return False, "message is to short"
        length_max = self.get(pid, "length_max")
        if length_max not in (None, "") and length > float(length_max):
            return False, "message is to long"
        return True, ""

    def id_lists(
        self,
        whitelist: Iterable[str] | None = None,
        blacklist: Iterable[str] | None = None,
        development: str = "",
    ) -> dict[str, list[str]]:
        """SIGNALduino_IdList: split protocols into MS/MU/MC/MN lists."""
        white = {str(x).strip() for x in whitelist or [] if str(x).strip()}
        black = {str(x).strip() for x in blacklist or [] if str(x).strip()}
        lists: dict[str, list[str]] = {"MS": [], "MU": [], "MC": [], "MN": []}
        self.ids_no_dispatch: set[str] = set()
        for pid in self.keys():
            develop_id = self.get(pid, "developId")
            if white:
                if pid not in white:
                    continue
            else:
                if pid in black:
                    continue
                if develop_id == "m":
                    if f"m{pid}" not in development:
                        # still demodulated but not dispatched (IDsNoDispatch)
                        self.ids_no_dispatch.add(pid)
                        continue
                elif develop_id == "p":
                    continue
                elif develop_id == "y" and f"y{pid}" not in development:
                    continue
            if self.get(pid, "format") == "manchester":
                lists["MC"].append(pid)
            elif self.get(pid, "modulation") is not None:
                lists["MN"].append(pid)
            elif self.get(pid, "sync") is not None:
                lists["MS"].append(pid)
            elif self.get(pid, "clockabs") is not None:
                lists["MU"].append(pid)
        for key in lists:
            lists[key].sort(key=_id_sort_key)
        return lists

    def rfmodes(self) -> list[str]:
        modes = {"SlowRF"}
        for pid in self.keys():
            mode = self.get(pid, "rfmode")
            if mode:
                modes.add(mode)
        return sorted(modes)
