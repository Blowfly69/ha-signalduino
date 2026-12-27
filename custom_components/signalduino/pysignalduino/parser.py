"""Core SIGNALduino message parser, demodulator and sendMsg builder.

Faithful Python port of the message processing in ``FHEM/00_SIGNALduino.pm``:
- Data-reduction expansion (``Ms``/``Mu``/``Mo`` binary compact format -> ``MS``/``MU``/``MO``)
- ``SIGNALduino_Parse_MS`` (synced ASK/OOK)
- ``SIGNALduino_Parse_MU`` (unsynced ASK/OOK, incl. ``filterfunc``)
- ``SIGNALduino_Parse_MC`` (Manchester)
- ``SIGNALduino_Parse_MN`` (xFSK / CC1101 packet mode)
- ``SIGNALduino_Set_sendMsg`` (protocol-based TX command generator: ``SR;`` / ``SM;`` / ``SC;`` / ``SN;``)
"""

from __future__ import annotations

import itertools
import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .protocols import ProtocolStore, bin_str_to_hex_str, hex_str_to_bin_str, perl_regex

_LOGGER = logging.getLogger(__name__)

_SYMBOL_MAP = {"one": "1", "zero": "0", "sync": "", "float": "F", "start": ""}

_RE_MS = re.compile(
    r"^MS;(?:P[0-7]=-?\d+;){3,8}D=[0-7]+;(?:[CS]P=[0-7];){2}"
    r"(?:(?:R=\d+;)|(?:O;)?|(?:m=?[0-9];)|(?:[sbeECA=0-9]+;))*$"
)
_RE_MU = re.compile(
    r"^(?=.*D=\d+)(?:MU;(?:P[0-7]=-?[0-9]{1,5};){2,8}"
    r"(?:(?:D=\d{2,};)|(?:CP=\d;)|(?:R=\d+;)?|(?:O;)?|(?:e;)?|(?:p;)?|(?:w=\d;)?)*)$"
)
_RE_MC = re.compile(
    r"^M[cC];LL=-\d+;LH=\d+;SL=-\d+;SH=\d+;D=[0-9A-F]+;C=\d+;L=\d+;(?:R=\d+;)?$"
)
_RE_MN = re.compile(
    r"^MN;D=Y?[0-9A-F]+;(?:R=[0-9]+;)?(?:A=-?[0-9]{1,3};)?$"
)
_HEX_INVERT = str.maketrans("0123456789ABCDEF", "FEDCBA9876543210")


def _perl_round(value: float, digits: int = 0) -> float:
    """Round half away from zero, matching FHEM::Core::Utils::Math::round."""
    factor = 10**digits
    if value >= 0:
        return math.floor(value * factor + 0.5) / factor
    return math.ceil(value * factor - 0.5) / factor


def calc_rssi(raw_rssi: int) -> float:
    """SIGNALduino_calcRSSI: convert CC1101 RSSI byte to dBm."""
    return ((raw_rssi - 256) / 2.0 - 74.0) if raw_rssi >= 128 else (raw_rssi / 2.0 - 74.0)


def expand_reduced_message(raw: bytes | str) -> str:
    """Decode firmware data-reduction frames (``\\x02M[suo];...;\\x03``).

    When ``CER`` (enable data reduction) is active on the firmware, ``MS``/``MU``
    messages are sent as ``Ms``/``Mu`` with binary-encoded pattern timings and
    nibbled data bytes.  This restores the standard ASCII ``MS;...``/``MU;...``
    representation (still wrapped in ``\\x02...\\x03`` if the input was).
    """
    if isinstance(raw, bytes):
        text = raw.decode("latin-1")
    else:
        text = raw
    text = text.rstrip("\r\n")
    m = re.match(r"^\x02(M[suo];.*;)\x03$", text, flags=re.DOTALL)
    if not m:
        return text

    body = m.group(1)
    parts: list[str] = []
    for msg_part in body.split(";"):
        if not msg_part:
            continue
        m0 = msg_part[0]
        mnr0 = ord(m0)
        m1 = msg_part[1:]
        if m0 == "M":
            parts.append(f"M{m1.upper()};")
        elif mnr0 > 127:
            p_idx = mnr0 & 7
            val_str = ""
            if len(m1) == 2:
                ml = ord(m1[0]) & 127
                mh = ord(m1[1]) & 127
                sign = "-" if (mnr0 & 0b00100000) != 0 else ""
                if mnr0 & 0b00010000:
                    ml += 128
                val_str = f"{sign}{mh * 256 + ml}"
            parts.append(f"P{p_idx}={val_str};")
        elif m0 in ("D", "d") and m1:
            part_d = "".join(f"{ord(ch) >> 4}{ord(ch) & 7}" for ch in m1)
            if m0 == "d":
                part_d = part_d[:-1]
            if part_d.startswith("8"):
                part_d = part_d[1:]
            parts.append(f"D={part_d};")
        elif m0 in ("C", "S") and len(m1) == 1:
            parts.append(f"{m0}P={m1};")
        elif m0 in ("o", "m"):
            parts.append(f"{m0}{m1};")
        elif re.fullmatch(r"[0-9A-Z]{1,2}", m1):
            parts.append(f"{m0}={int(m1, 16)};")
        elif re.fullmatch(r"[0-9a-zA-Z]", m0):
            parts.append(f"{m0}={m1};" if m1 else f"{m0};")
    return "\x02" + "".join(parts) + "\x03"


def split_message(rmsg: str) -> dict[str, Any]:
    """SIGNALduino_Split_Message."""
    ret: dict[str, Any] = {}
    patterns: dict[str, int] = {}
    for part in rmsg.split(";"):
        if not part:
            continue
        if re.match(r"^M.", part):
            ret["messagetype"] = part
        elif re.match(r"^P\d=-?\d{2,}$", part) or re.match(r"^[SL][LH]=-?\d{2,}$", part):
            key, val = part.split("=", 1)
            if key.startswith("P"):
                key = key[1:]
            patterns[key] = int(val)
        elif re.match(r"^D=\d+$", part) or re.match(r"^D=Y?[A-F0-9]+$", part):
            ret["rawData"] = part[2:]
        elif re.match(r"^SP=([0-9])$", part):
            ret["syncidx"] = part[3:]
        elif re.match(r"^CP=([0-9])$", part):
            ret["clockidx"] = part[3:]
        elif re.match(r"^L=\d+$", part):
            ret["mcbitnum"] = int(part[2:])
        elif re.match(r"^C=\d+$", part):
            ret["clockabs"] = int(part[2:])
        elif re.match(r"^R=\d+$", part):
            ret["rssi"] = int(part[2:])
        elif re.match(r"^A=(-?[0-9]{1,3})$", part):
            ret["freqest"] = int(part[2:])
    ret["pattern"] = patterns
    return ret


def _in_tol(value: float, target: float, tol: float) -> bool:
    return abs(value - target) <= tol


def _pattern_exists(
    search: list[float],
    pattern_list: dict[str, float],
    data: str,
) -> str | None:
    """SIGNALduino_PatternExists."""
    indexer: list[float] = []
    sumlist: list[list[str]] = []
    seen: set[float] = set()

    for sp in search:
        if sp in seen:
            continue
        abs_sp = abs(sp)
        if abs_sp > 16:
            tol = abs_sp * 0.18
        elif abs_sp > 3:
            tol = abs_sp * 0.3
        else:
            tol = 1.0

        gaps = {k: abs(v - sp) for k, v in pattern_list.items() if abs(v - sp) <= tol}
        if not gaps:
            return None
        closest = sorted(gaps.keys(), key=lambda k: (gaps[k], k))
        seen.add(sp)
        indexer.append(sp)
        sumlist.append(closest)

    for combo in itertools.product(*sumlist):
        if len(set(combo)) != len(combo):
            continue
        mapping = dict(zip(indexer, combo))
        candidate = "".join(mapping[v] for v in search)
        if candidate in data:
            return candidate
    return None


def _fill_pattern_lookup(
    symbol: list[float],
    representation: str,
    pattern_list: dict[str, float],
    raw_data: str,
    lookup: dict[str, str],
    end_lookup: dict[str, str],
) -> str | None:
    pstr = _pattern_exists(symbol, pattern_list, raw_data)
    if pstr is None:
        return None
    lookup[pstr] = representation
    short = pstr[:-1]
    if short not in end_lookup:
        end_lookup[short] = representation
    return pstr


def _filter_sign(
    raw_data: str, pattern_list_raw: dict[str, int]
) -> tuple[str, dict[str, float]]:
    """SIGNALduino_filterSign."""
    pat: dict[str, float] = {k: float(abs(v)) for k, v in pattern_list_raw.items()}
    buckets: dict[str, float] = {}
    for key in list(pat.keys()):
        in_tol = False
        for b_key in list(buckets.keys()):
            if _in_tol(pat[key], buckets[b_key], buckets[b_key] * 0.25):
                raw_data = raw_data.replace(key, b_key)
                buckets[b_key] = (buckets[b_key] + pat[key]) / 2.0
                del pat[key]
                in_tol = True
                break
        if not in_tol:
            buckets[key] = abs(pat[key])
    return raw_data, pat


def _comp_pattern(
    raw_data: str, pattern_list_raw: dict[str, int]
) -> tuple[str, dict[str, float]]:
    """SIGNALduino_compPattern."""
    pat: dict[str, float] = {k: float(v) for k, v in pattern_list_raw.items()}
    buckets: dict[str, float] = {}
    for key in list(pat.keys()):
        in_tol = False
        for b_key in list(buckets.keys()):
            if _in_tol(pat[key], buckets[b_key], abs(buckets[b_key] * 0.4)):
                raw_data = raw_data.replace(key, b_key)
                buckets[b_key] = (buckets[b_key] + pat[key]) / 2.0
                del pat[key]
                in_tol = True
                break
        if not in_tol:
            buckets[key] = pat[key]
    return raw_data, pat


def _filter_mc(
    store: ProtocolStore,
    pid: str,
    raw_data: str,
    pattern_list_raw: dict[str, int],
) -> tuple[str, dict[str, float]]:
    """SIGNALduino_filterMC."""
    clockabs = float(store.get(pid, "clockabs"))
    syncabs = float(store.check(pid, "syncabs", 0))
    ht = 0
    bit_data: list[str] = []
    for pulse in raw_data:
        if pulse not in pattern_list_raw:
            continue
        pval = pattern_list_raw[pulse]
        apval = abs(pval)
        if _in_tol(clockabs, apval, clockabs * 0.5):
            hasbit = ht
            ht ^= 1
        elif _in_tol(clockabs * 2, apval, clockabs * 0.5):
            hasbit = 1
            ht = 1
        elif _in_tol(syncabs + 2 * clockabs, apval, clockabs * 0.5):
            hasbit = 1
            ht = 1
        else:
            ht = 0
            hasbit = 0
        if hasbit:
            bit_data.append("1" if pval > 0 else "0")
    return "".join(bit_data), {"0": 0.0, "1": clockabs}


@dataclass
class Dispatch:
    """One demodulated protocol match produced by ``SignalduinoParser``."""

    protocol_id: str
    protocol_name: str
    clientmodule: str | None
    dmsg: str
    rmsg: str
    rssi: float | None = None
    freq_afc: int | None = None
    bit_length: int = 0


def _get_method(name: str | None):
    if not name:
        return None
    try:
        from . import methods
    except ImportError:  # pragma: no cover
        return None
    return methods.get_method(name)


class SignalduinoParser:
    """Stateful (or stateless) SIGNALduino radio message parser."""

    def __init__(
        self,
        store: ProtocolStore | None = None,
        *,
        whitelist: Iterable[str] | None = None,
        blacklist: Iterable[str] | None = None,
        development: str = "",
        max_mu_msg_repeat: int = 4,
        firmware_version: str = "",
        dedup_window_s: float = 0.0,
        double_msg_ids: Iterable[str] | None = None,
    ) -> None:
        self.store = store or ProtocolStore()
        self.id_lists = self.store.id_lists(
            whitelist=whitelist, blacklist=blacklist, development=development
        )
        self.max_mu_msg_repeat = max_mu_msg_repeat
        self.firmware_version = firmware_version
        self.dedup_window_s = dedup_window_s
        self.double_msg_ids = {str(x) for x in (double_msg_ids or [])}
        self._last_dmsg: str = ""
        self._last_dispatched_dmsg: str = ""
        self._last_dispatched_time: float = 0.0

    def _module_match(self, pid: str, dmsg: str) -> bool:
        mod_regex = perl_regex(self.store.get(pid, "modulematch"))
        if mod_regex is not None and re.search(mod_regex, dmsg) is None:
            return False
        if pid in getattr(self.store, "ids_no_dispatch", set()):
            return False
        return True

    def _accept_dispatch(self, dispatch: Dispatch, now: float | None = None) -> bool:
        """Duplicate & doubleMsgCheck filter matching SD_Message::Dispatch."""
        if self.dedup_window_s <= 0 and not self.double_msg_ids:
            return True
        now = time.monotonic() if now is None else now
        dmsg = dispatch.dmsg
        dmsg_equal = dmsg == self._last_dmsg
        if not dmsg_equal:
            self._last_dmsg = dmsg
            if dispatch.protocol_id in self.double_msg_ids:
                return False
        if self.dedup_window_s <= 0:
            return True
        dispatchequals = str(self.store.check(dispatch.protocol_id, "dispatchequals", "false"))
        if dispatchequals == "true":
            return False
        if (
            self._last_dispatched_dmsg != dmsg
            or (self._last_dispatched_time + self.dedup_window_s) < now
        ):
            self._last_dispatched_dmsg = dmsg
            self._last_dispatched_time = now
            return True
        return False

    def _make_dispatch(
        self,
        pid: str,
        dmsg: str,
        rmsg: str,
        rssi: float | None,
        freq_afc: int | None = None,
        bit_length: int = 0,
    ) -> Dispatch | None:
        if dmsg.startswith("U"):
            return None
        if pid in ("74", "74.1"):
            dmsg = dmsg.lower()
        item = Dispatch(
            protocol_id=pid,
            protocol_name=str(self.store.check(pid, "name", pid)),
            clientmodule=self.store.get(pid, "clientmodule"),
            dmsg=dmsg,
            rmsg=rmsg,
            rssi=rssi,
            freq_afc=freq_afc,
            bit_length=bit_length,
        )
        return item if self._accept_dispatch(item) else None

    # -- top-level entry ----------------------------------------------------
    def parse(self, raw_line: bytes | str) -> list[Dispatch]:
        """Parse a raw line from the SIGNALduino firmware.

        Accepts either framed ``\\x02MS;...;\\x03`` (incl. data-reduced
        ``\\x02Ms;...;\\x03``) or bare ``MS;...;`` / ``MU;...;`` / ``MC;...;`` /
        ``MN;...;`` strings.
        """
        text = expand_reduced_message(raw_line).strip("\r\n")
        m = re.match(r"^\x02(M.;.*;)\x03$", text)
        if m:
            rmsg = m.group(1)
        elif re.match(r"^M[SUMCsuNc];.*;$", text):
            rmsg = text
        else:
            return []

        mtype = rmsg[:2].upper()
        if mtype == "MS" and self.id_lists["MS"]:
            return self.parse_ms(rmsg)
        if mtype == "MU" and self.id_lists["MU"]:
            return self.parse_mu(rmsg)
        if mtype == "MC" and self.id_lists["MC"]:
            return self.parse_mc(rmsg)
        if mtype == "MN" and self.id_lists["MN"]:
            return self.parse_mn(rmsg)
        return []

    # -- MS -----------------------------------------------------------------
    def parse_ms(self, rmsg: str) -> list[Dispatch]:
        if not _RE_MS.match(rmsg):
            return []
        parts = split_message(rmsg)
        clockidx = parts.get("clockidx")
        syncidx = parts.get("syncidx")
        raw_data = parts.get("rawData")
        if clockidx is None or syncidx is None or not raw_data:
            return []
        patterns = parts["pattern"]
        if clockidx not in patterns or patterns[clockidx] == 0:
            return []

        rssi = calc_rssi(parts["rssi"]) if "rssi" in parts else None
        clockabs = patterns[clockidx]
        pattern_list = {k: _perl_round(v / clockabs, 1) for k, v in patterns.items()}
        signal_length = len(raw_data)
        results: list[Dispatch] = []

        for pid in self.id_lists["MS"]:
            proto_clock = self.store.num(pid, "clockabs", 0) or 0
            if proto_clock > 0 and not _in_tol(proto_clock, clockabs, abs(clockabs * 0.30)):
                continue

            lookup: dict[str, str] = {}
            end_lookup: dict[str, str] = {}
            one_pat = self.store.get(pid, "one")
            if not one_pat:
                continue
            signal_width = len(one_pat)
            message_start = 0
            matched = True

            for key in ("sync", "one", "zero", "float"):
                sym = self.store.get(pid, key)
                if sym is None:
                    continue
                found = _fill_pattern_lookup(
                    sym, _SYMBOL_MAP[key], pattern_list, raw_data, lookup, end_lookup
                )
                if found is None:
                    if key != "float":
                        matched = False
                        break
                    continue
                if key == "sync":
                    message_start = raw_data.find(found) + len(found)
                    bit_length = (signal_length - message_start) / signal_width
                    if (self.store.num(pid, "length_min", -1) or -1) > bit_length:
                        matched = False
                        break
                    end_lookup.clear()

            if not matched or not lookup:
                continue

            bit_msg: list[str] = []
            reconstruct = self.store.get(pid, "reconstructBit") is not None
            for i in range(message_start, len(raw_data), signal_width):
                sig_str = raw_data[i : i + signal_width]
                if sig_str in lookup:
                    if lookup[sig_str] != "":
                        bit_msg.append(lookup[sig_str])
                elif reconstruct:
                    if len(sig_str) == signal_width:
                        sig_str = sig_str[:-1]
                    if sig_str in end_lookup:
                        bit_msg.append(end_lookup[sig_str])
                    break
                else:
                    break

            ok, _ = self.store.length_in_range(pid, len(bit_msg))
            if not ok:
                continue

            padwith = int(self.store.num(pid, "paddingbits", 4) or 4)
            while len(bit_msg) % padwith > 0:
                bit_msg.append("0")

            post_name = self.store.method_name(pid, "postDemodulation")
            if post_name:
                fn = _get_method(post_name)
                if fn is None:
                    _LOGGER.debug("Unknown postDemodulation method %s for id %s", post_name, pid)
                    continue
                rcode, bit_msg = fn(self.store, "signalduino", bit_msg)
                if rcode < 1:
                    continue

            hex_val = bin_str_to_hex_str("".join(bit_msg))
            if hex_val is None:
                continue
            preamble = str(self.store.check(pid, "preamble", ""))
            postamble = str(self.store.check(pid, "postamble", ""))
            dmsg = f"{preamble}{hex_val}{postamble}"

            if self._module_match(pid, dmsg):
                disp = self._make_dispatch(pid, dmsg, rmsg, rssi, bit_length=len(bit_msg))
                if disp is not None:
                    results.append(disp)
        return results

    # -- MU -----------------------------------------------------------------
    def parse_mu(self, rmsg: str) -> list[Dispatch]:
        if not _RE_MU.match(rmsg):
            return []
        parts = split_message(rmsg)
        if parts.get("clockidx") is None or not parts.get("rawData"):
            return []
        rssi = calc_rssi(parts["rssi"]) if "rssi" in parts else None
        pattern_list_raw: dict[str, int] = dict(parts["pattern"])
        results: list[Dispatch] = []

        for pid in self.id_lists["MU"]:
            clockabs = self.store.num(pid, "clockabs", 1) or 1
            raw_data = parts["rawData"]

            filterfunc = self.store.get(pid, "filterfunc")
            if filterfunc == "SIGNALduino_filterSign":
                raw_data, tmp_pat = _filter_sign(raw_data, pattern_list_raw)
                pattern_list = {k: _perl_round(v / clockabs, 1) for k, v in tmp_pat.items()}
            elif filterfunc == "SIGNALduino_compPattern":
                raw_data, tmp_pat = _comp_pattern(raw_data, pattern_list_raw)
                pattern_list = {k: _perl_round(v / clockabs, 1) for k, v in tmp_pat.items()}
            elif filterfunc == "SIGNALduino_filterMC":
                raw_data, tmp_pat = _filter_mc(self.store, pid, raw_data, pattern_list_raw)
                pattern_list = {k: _perl_round(v / clockabs, 1) for k, v in tmp_pat.items()}
            elif filterfunc:
                continue
            else:
                pattern_list = {
                    k: _perl_round(v / clockabs, 1) for k, v in pattern_list_raw.items()
                }

            start_str = ""
            start_sym = self.store.get(pid, "start")
            if isinstance(start_sym, list):
                found_start = _pattern_exists(start_sym, pattern_list, raw_data)
                if found_start is None:
                    continue
                pos = raw_data.find(found_start)
                if pos == -1:
                    continue
                start_str = found_start
                raw_data = raw_data[pos:]

            lookup: dict[str, str] = {}
            end_lookup: dict[str, str] = {}
            alts: list[str] = []
            matched = True
            for key in ("one", "zero", "float"):
                sym = self.store.get(pid, key)
                if sym is None:
                    continue
                found = _fill_pattern_lookup(
                    sym, _SYMBOL_MAP[key], pattern_list, raw_data, lookup, end_lookup
                )
                if found is None:
                    if key != "float":
                        matched = False
                        break
                    continue
                if found:
                    alts.append(re.escape(found))
            if not matched or not alts:
                continue

            one_pat = self.store.get(pid, "one")
            signal_width = len(one_pat)
            length_min = int(self.store.num(pid, "length_min", 8) or 8)
            length_max_raw = self.store.get(pid, "length_max")
            length_max = int(length_max_raw) if length_max_raw not in (None, "") else 0

            sig_re = f"(?:{'|'.join(alts)}){{{length_min},}}"
            reconstruct = self.store.get(pid, "reconstructBit") is not None
            if reconstruct and end_lookup:
                sig_re += "(?:" + "|".join(re.escape(k) for k in end_lookup) + ")?"
            full_re = re.compile(f"(?:{re.escape(start_str)})({sig_re})")

            nr_dispatch = 0
            for m in full_re.finditer(raw_data):
                chunk = m.group(1)
                pairs = [chunk[i : i + signal_width] for i in range(0, len(chunk), signal_width)]
                if length_max and len(pairs) > length_max:
                    continue

                bit_msg: list[str] = []
                for sig_str in pairs:
                    if sig_str in lookup:
                        bit_msg.append(lookup[sig_str])
                    elif reconstruct and sig_str in end_lookup:
                        bit_msg.append(end_lookup[sig_str])

                post_name = self.store.method_name(pid, "postDemodulation")
                if post_name:
                    fn = _get_method(post_name)
                    if fn is None:
                        _LOGGER.debug("Unknown postDemodulation %s for id %s", post_name, pid)
                        continue
                    rcode, bit_msg = fn(self.store, "signalduino", bit_msg)
                    if rcode < 1:
                        continue

                padwith = int(self.store.num(pid, "paddingbits", 4) or 4)
                while len(bit_msg) % padwith > 0:
                    bit_msg.append("0")

                bit_length = len(bit_msg)
                dmsg_body = "".join(bit_msg)
                if int(self.store.num(pid, "dispatchBin", 0) or 0) == 0:
                    hex_val = bin_str_to_hex_str(dmsg_body)
                    if hex_val is None:
                        continue
                    dmsg_body = hex_val

                if int(self.store.num(pid, "remove_zero", 0) or 0):
                    dmsg_body = dmsg_body.lstrip("0")

                preamble = str(self.store.check(pid, "preamble", ""))
                postamble = str(self.store.check(pid, "postamble", ""))
                dmsg = f"{preamble}{dmsg_body}{postamble}"

                if self._module_match(pid, dmsg):
                    nr_dispatch += 1
                    disp = self._make_dispatch(pid, dmsg, rmsg, rssi, bit_length=bit_length)
                    if disp is not None:
                        results.append(disp)
                    if nr_dispatch >= self.max_mu_msg_repeat:
                        break
        return results

    # -- MC -----------------------------------------------------------------
    def parse_mc(self, rmsg: str) -> list[Dispatch]:
        if not _RE_MC.match(rmsg):
            return []
        parts = split_message(rmsg)
        clock = parts.get("clockabs")
        mcbitnum = parts.get("mcbitnum")
        raw_data = parts.get("rawData")
        if clock is None or mcbitnum is None or not raw_data:
            return []
        rssi = calc_rssi(parts["rssi"]) if "rssi" in parts else None
        mtype = parts.get("messagetype", "MC")
        raw_inverted = raw_data.translate(_HEX_INVERT)
        results: list[Dispatch] = []

        for pid in self.id_lists["MC"]:
            clockrange = self.store.get(pid, "clockrange")
            if not clockrange or len(clockrange) < 2:
                continue
            length_min = int(self.store.num(pid, "length_min", 0) or 0)
            if not (clockrange[0] < clock < clockrange[1] and len(raw_data) * 4 >= length_min):
                continue

            polarity_invert = 1 if self.store.check(pid, "polarity", "") == "invert" else 0
            if mtype == "Mc" or self.firmware_version.startswith("V 3.2."):
                polarity_invert ^= 1

            bit_data = hex_str_to_bin_str(raw_inverted if polarity_invert else raw_data)
            method_name = self.store.method_name(pid, "method") or "MCRAW"
            fn = _get_method(method_name)
            if fn is None:
                _LOGGER.debug("Unknown MC method %s for id %s", method_name, pid)
                continue

            eff_bitnum = min(mcbitnum, len(bit_data))
            rcode, res = fn(self.store, "signalduino", bit_data, pid, eff_bitnum)
            if rcode == -1 or res is None:
                continue

            preamble = str(self.store.check(pid, "preamble", ""))
            dmsg = f"{preamble}{res}"
            if self._module_match(pid, dmsg):
                disp = self._make_dispatch(pid, dmsg, rmsg, rssi, bit_length=eff_bitnum)
                if disp is not None:
                    results.append(disp)
        return results

    # -- MN -----------------------------------------------------------------
    def parse_mn(self, rmsg: str) -> list[Dispatch]:
        if not _RE_MN.match(rmsg):
            return []
        parts = split_message(rmsg)
        raw_data = parts.get("rawData", "")
        if not raw_data:
            return []
        if raw_data.startswith("Y"):
            raw_data = raw_data[1:]
        rssi = calc_rssi(parts["rssi"]) if "rssi" in parts else None
        freq_afc = None
        if "freqest" in parts:
            freq_afc = int(_perl_round(26000000 / 16384 * parts["freqest"] / 1000, 0))
        results: list[Dispatch] = []

        for pid in self.id_lists["MN"]:
            if not self.store.get(pid, "rfmode"):
                continue
            ok, _ = self.store.length_in_range(pid, len(raw_data))
            if not ok:
                continue
            match_re = perl_regex(self.store.get(pid, "regexMatch"))
            if match_re is not None and re.search(match_re, raw_data) is None:
                continue

            method_name = self.store.method_name(pid, "method")
            if method_name:
                fn = _get_method(method_name)
                if fn is None:
                    _LOGGER.debug("Unknown MN method %s for id %s", method_name, pid)
                    continue
                ret = fn(self.store, raw_data)
                if not isinstance(ret, tuple) or len(ret) != 1:
                    continue
                converted = ret[0]
            else:
                converted = raw_data

            preamble = str(self.store.check(pid, "preamble", ""))
            dmsg = f"{preamble}{converted}"
            disp = self._make_dispatch(
                pid, dmsg, rmsg, rssi, freq_afc=freq_afc, bit_length=len(raw_data) * 4
            )
            if disp is not None:
                results.append(disp)
        return results

    # -- TX builder (SIGNALduino_Set_sendMsg) -------------------------------
    def build_send_msg(
        self,
        spec: str,
        *,
        cc1101_available: bool = False,
        it_clock: int = 250,
    ) -> str:
        """Convert FHEM ``sendMsg`` specification into a firmware TX command.

        Example inputs:
        - ``P3#is0F0F0FFFF0FF#R6`` -> ``SR;R=6;P0=...;D=...;``
        - ``P17#0101...#R6`` -> ``SR;R=6;...``
        - ``P12#0xABCDEF#R3`` -> ``SM;R=3;C=...;D=ABCDEF;``
        - Raw firmware strings starting with ``SR;``, ``SC;``, ``SM;``, ``SN;``
          are returned unchanged.
        """
        if re.match(r"^S[RCMN];", spec):
            return spec

        parts = spec.split("#")
        if len(parts) < 2 or not parts[0].startswith("P"):
            raise ValueError(f"Invalid sendMsg format: {spec!r}")

        protocol = parts[0][1:]
        if not self.store.exists(protocol):
            raise ValueError(f"Unknown protocol: {protocol}")

        data = parts[1]
        data_is_hex = False
        if data.startswith("0x"):
            data_is_hex = True
            data = data[2:]

        repeats = 1
        clock: int | None = None
        frequency = ""
        for extra in parts[2:]:
            if not extra:
                continue
            tag, val = extra[0], extra[1:]
            if tag == "R":
                repeats = int(val)
            elif tag == "C":
                clock = int(val)
            elif tag == "F" and cc1101_available:
                frequency = val

        if cc1101_available:
            if not frequency:
                frequency = str(self.store.check(protocol, "frequency", ""))
            if frequency:
                frequency = f"F={frequency};"
        else:
            frequency = ""

        # Manchester (SM / SC)
        if self.store.get(protocol, "format") == "manchester":
            cr = self.store.get(protocol, "clockrange")
            if clock is None:
                clock = int(_perl_round((cr[0] + cr[1]) / 2.0, 0))
            intro = str(self.store.check(protocol, "msgIntro", ""))
            outro = str(self.store.check(protocol, "msgOutro", ""))
            if intro or outro:
                intro = f"SC;R={repeats};{intro}"
                repeats = 0
            rep_str = f"R={repeats};" if repeats > 0 else ""
            return f"{intro}SM;{rep_str}C={clock};D={data};{outro}{frequency}"

        # xFSK (SN)
        if (
            self.store.get(protocol, "register") is not None
            and self.store.get(protocol, "rfmode") is not None
        ):
            rep_str = f"R={repeats};" if repeats > 0 else ""
            return f"SN;{rep_str}D={data};"

        # ASK/OOK (SR)
        if protocol == "3" or data.startswith("is"):
            if data.startswith("is"):
                data = data[2:]
            conv = _get_method("ConvITV1_tristateToBit")
            if conv is not None:
                res = conv(self.store, data)
                data = res[1] if isinstance(res, tuple) else res
            else:
                data = (
                    data.replace("0", "00")
                    .replace("F", "01")
                    .replace("1", "11")
                    .replace("D", "10")
                )

        if clock is None:
            proto_clock = self.store.num(protocol, "clockabs", 0) or 0
            clock = int(proto_clock) if proto_clock > 1 else it_clock

        if data_is_hex:
            data = hex_str_to_bin_str(data)

        pattern_hash: dict[float, int] = {}
        signal_hash: dict[str, str] = {}
        pattern_parts: list[str] = []
        cnt = 0

        for item in ("preSync", "sync", "start", "one", "zero", "float", "pause", "end", "universal"):
            val = self.store.get(protocol, item)
            if not isinstance(val, list):
                continue
            seq: list[str] = []
            for p in val:
                if p not in pattern_hash:
                    pattern_hash[p] = cnt
                    pattern_parts.append(f"P{cnt}={int(p * clock)};")
                    cnt += 1
                seq.append(str(pattern_hash[p]))
            signal_hash[item] = "".join(seq)

        bitconv = {
            "1": "one",
            "0": "zero",
            "D": "float",
            "F": "float",
            "P": "pause",
            "U": "universal",
        }
        sig_data = ["D="]
        for key in ("preSync", "sync", "start"):
            if key in signal_hash:
                sig_data.append(signal_hash[key])
        for ch in data:
            mapped = bitconv.get(ch)
            if mapped and mapped in signal_hash:
                sig_data.append(signal_hash[mapped])
        if "end" in signal_hash:
            sig_data.append(signal_hash["end"])

        return f"SR;R={repeats};{''.join(pattern_parts)}{''.join(sig_data)};{frequency}"
