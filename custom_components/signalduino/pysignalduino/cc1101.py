"""CC1101 transceiver helpers ported from FHEM SD_CC1101.pm / 00_SIGNALduino.pm."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .protocols import ProtocolStore

MOD_FORMAT = ("2-FSK", "GFSK", "-", "ASK/OOK", "4-FSK", "-", "-", "MSK")
SYNC_MOD = (
    "No preamble/sync",
    "15/16 sync word bits detected",
    "16/16 sync word bits detected",
    "30/32 sync word bits detected",
    "No preamble/sync, carrier-sense above threshold",
    "15/16 + carrier-sense above threshold",
    "16/16 + carrier-sense above threshold",
    "30/32 + carrier-sense above threshold",
)
AMPL_LIST = (24, 27, 30, 33, 36, 38, 40, 42)

CC1101_FACTORY_REGISTER = (
    "000D", "012E", "022D", "0347",
    "04D3", "0591", "063D", "0704",
    "0832", "0900", "0A00", "0B06",
    "0C00", "0D10", "0EB0", "0F71",
    "1057", "11C4", "1230", "1323",
    "14B9", "1500", "1607", "1700",
    "1818", "1914", "1A6C", "1B07",
    "1C00", "1D91", "1E87", "1F6B",
    "20F8", "21B6", "2211", "23E9",
    "242A", "2500", "261F", "2741",
    "2800",
)

PATABLE: dict[int, dict[str, str]] = {
    433: {
        "-30_dBm": "12",
        "-20_dBm": "0E",
        "-15_dBm": "1D",
        "-10_dBm": "34",
        "-5_dBm": "68",
        "0_dBm": "60",
        "5_dBm": "84",
        "7_dBm": "C8",
        "10_dBm": "C0",
    },
    868: {
        "-30_dBm": "03",
        "-20_dBm": "0F",
        "-15_dBm": "1E",
        "-10_dBm": "27",
        "-5_dBm": "67",
        "0_dBm": "50",
        "5_dBm": "81",
        "7_dBm": "CB",
        "10_dBm": "C2",
    },
}

VALID_REGISTERS = {f"{i:02X}" for i in range(0x2F)}


@dataclass
class CC1101Config:
    frequency_mhz: float
    bandwidth_khz: int
    rampl_db: int
    sens_db: int
    datarate_kbaud: float
    modulation: str
    syncmod: str | None = None
    deviation_khz: float | None = None
    raw: str = ""

    def summary(self) -> str:
        base = (
            f"Freq: {self.frequency_mhz:.3f} MHz, Bandwidth: {self.bandwidth_khz} kHz, "
            f"rAmpl: {self.rampl_db} dB, sens: {self.sens_db} dB, "
            f"DataRate: {self.datarate_kbaud:.2f} kBaud, Modulation: {self.modulation}"
        )
        if self.syncmod is not None and self.deviation_khz is not None:
            base += f", Syncmod: {self.syncmod}, Deviation: {self.deviation_khz:.2f} kHz"
        return base


def parse_ccconf(line: str) -> CC1101Config | None:
    """Parse response to ``C0DnF`` (``C0Dn11=<hex>``)."""
    m = re.search(r"C0Dn11=([A-Fa-f0-9]+)", line)
    if not m:
        return None
    hex_str = m.group(1)
    if len(hex_str) < 34:
        return None

    def reg(addr: int) -> int:
        pos = (addr - 0x0D) * 2
        return int(hex_str[pos : pos + 2], 16)

    r0d, r0e, r0f = reg(0x0D), reg(0x0E), reg(0x0F)
    r10, r11, r12 = reg(0x10), reg(0x11), reg(0x12)
    r15, r1b, r1d = reg(0x15), reg(0x1B), reg(0x1D)

    freq = 26.0 * ((r0d * 256 + r0e) * 256 + r0f) / 65536.0
    bw = int(26000 / (8 * (4 + ((r10 >> 4) & 3)) * (1 << ((r10 >> 6) & 3))))
    rampl = AMPL_LIST[r1b & 7]
    sens = 4 + 4 * (r1d & 3)
    datarate = ((256 + r11) * (2 ** (r10 & 15))) * 26000000 / (2**28) / 1000.0
    mod_idx = (r12 >> 4) & 7
    modulation = MOD_FORMAT[mod_idx] if mod_idx < len(MOD_FORMAT) else "-"

    syncmod = None
    deviation = None
    if modulation != "ASK/OOK":
        syncmod = SYNC_MOD[r12 & 7]
        deviation = round((8 + (r15 & 7)) * (2 ** ((r15 >> 4) & 7)) * 26000 / (2**17), 2)

    return CC1101Config(
        frequency_mhz=round(freq, 3),
        bandwidth_khz=bw,
        rampl_db=rampl,
        sens_db=sens,
        datarate_kbaud=round(datarate, 2),
        modulation=modulation,
        syncmod=syncmod,
        deviation_khz=deviation,
        raw=line,
    )


def parse_patable(line: str, freq_mhz: float = 433.92) -> str | None:
    """Parse response to ``C3E`` (``C3E = 00 84 ...``)."""
    m = re.match(r"^C3E\s*=\s*(.+)$", line.strip())
    if not m:
        return None
    band = 868 if 863 <= freq_mhz <= 870 else 433
    val = line.strip()[9:11].upper() if len(line.strip()) >= 11 else ""
    for dbm, code in PATABLE[band].items():
        if code == val:
            return f"{line.strip()} => {dbm}"
    return line.strip()


def write_init_commands() -> list[str]:
    """SIDLE, SFRX, SRX."""
    return ["WS36", "WS3A", "WS34"]


def freq_commands(freq_mhz: float) -> list[str]:
    """Firmware commands to set CC1101 frequency (FREQ2..0 = 0x0D..0x0F)."""
    f = int(freq_mhz / 26.0 * 65536.0)
    f2 = (f >> 16) & 0xFF
    f1 = (f >> 8) & 0xFF
    f0 = f & 0xFF
    return [f"W0F{f2:02x}", f"W10{f1:02x}", f"W11{f0:02x}", *write_init_commands()]


def patable_commands(power_dbm: str, freq_mhz: float = 433.92) -> list[str]:
    """Firmware commands to set TX power (e.g. ``'5_dBm'``, ``'10_dBm'``)."""
    band = 868 if 863 <= freq_mhz <= 870 else 433
    if power_dbm not in PATABLE[band]:
        raise ValueError(f"Unsupported patable value {power_dbm!r} for {band} MHz")
    return [f"x{PATABLE[band][power_dbm]}", *write_init_commands()]


def _apply_freq_offset(registers: list[str], offset_khz: float) -> list[str]:
    if not offset_khz:
        return registers
    reg_map = {r[:2].upper(): int(r[2:4], 16) for r in registers if len(r) == 4}
    if not all(k in reg_map for k in ("0D", "0E", "0F")):
        return registers
    steps = offset_khz * 65536.0 / 26000.0
    freq = (reg_map["0D"] << 16 | reg_map["0E"] << 8 | reg_map["0F"]) + int(
        steps + (-0.5 if steps < 0 else 0.5)
    )
    new_vals = {
        "0D": (freq >> 16) & 0xFF,
        "0E": (freq >> 8) & 0xFF,
        "0F": freq & 0xFF,
    }
    return [
        f"{r[:2].upper()}{new_vals[r[:2].upper()]:02X}" if r[:2].upper() in new_vals else r
        for r in registers
    ]


def rfmode_commands(
    store: ProtocolStore,
    rfmode: str,
    *,
    volatile: bool = False,
    freq_offset_khz: float = 0.0,
) -> list[str]:
    """Build firmware commands to switch CC1101 rfmode (SlowRF, LaCrosse_mode1, ...)."""
    cmd_write = "w" if volatile else "W"
    cmd_config = "CV" if volatile else "C"
    cmds: list[str] = [f"{cmd_config}DW"]

    if rfmode == "SlowRF":
        if volatile:
            regs = _apply_freq_offset(list(CC1101_FACTORY_REGISTER), freq_offset_khz)
            cmds.extend(["WS36", "WS3A"])
            for r in regs:
                cmds.append(f"{cmd_write}{int(r[:2], 16) + 2:02X}{r[2:4]}")
            cmds.extend(write_init_commands())
        else:
            cmds.append("e")
        return cmds

    for pid in store.keys():
        if store.get(pid, "rfmode") == rfmode:
            regs = store.get(pid, "register")
            if regs:
                regs = _apply_freq_offset(list(regs), freq_offset_khz)
                cmds.extend(["WS36", "WS3A"])
                for r in regs:
                    cmds.append(f"{cmd_write}{int(r[:2], 16) + 2:02X}{r[2:4]}")
                cmds.extend(write_init_commands())
                if rfmode.startswith("WMBus_"):
                    cmds.append(f"{cmd_config}DT" if rfmode == "WMBus_S" else f"{cmd_config}ET")
                    cmds.append(f"{cmd_config}EW")
                return cmds

    raise ValueError(f"Unknown rfmode: {rfmode}")
