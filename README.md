# ALPHA STATUS ! 

# SIGNALduino for Home Assistant

Home Assistant custom integration (HACS-compatible) for **unmodified** [SIGNALduino / SIGNALESP / SIGNALduino32](https://github.com/RFD-FHEM/SIGNALDuino) firmware from the FHEM project ([RFFHEM](https://github.com/RFD-FHEM/RFFHEM)).

The Arduino/ESP firmware stays 100% untouched. This integration takes over the host-side responsibilities of FHEM (`00_SIGNALduino.pm`, `SD_Protocols.pm`, `SD_CC1101.pm`) together with the most common device decoders.

## Features

- **Connectivity**:
  - **USB / Serial** (Arduino Nano, Pro Mini, MapleMini, Radino – default 57600 baud)
  - **Network / TCP** (SIGNALESP, ESP8266, ESP32, `ser2net` – default port 23)
  - Firmware-compatible handshake (`XQ` → `V` → `XE`), automatic CC1101 detection, keepalive (`P` → `OK`), and automatic reconnect.
- **Message Parser**:
  - Full FHEM protocol table (`SD_Protocols/Data.pm` v1.60, 161 protocols) covering `MS`, `MU`, `MC` (Manchester), and `MN` (xFSK / CC1101).
  - Decoding of firmware data-reduction frames (`Ms`/`Mu`/`Mo`).
  - All 38 demodulation and conversion helper methods from `SD_Protocols.pm`.
- **Automatic Device Decoders**:
  - **Weather & Environmental Sensors**:
    - `SD_WS` (all 35 protocols: Bresser 5-in-1/6-in-1/7-in-1/lightning/pool, TFA, Auriol, EuroChron, Fine Offset / Ecowitt WH2/WH31/WH40/WH51/WH57, Inkbird, Sainlogic, EMOS, etc.)
    - `SD_WS07` (EAS800z, Hama, Mebus, Auriol AFW 2 A1, Eurochron)
    - `Hideki` (Hideki, TFA, Cresta, Bresser thermo/hygro, rain, wind, UV)
    - `CUL_TCM97001` (TCM, Mebus, GT_WT_02, Prologue, Rubicson, Auriol, KW9010, Ventus W155/W174, PFR_130, ABS700, etc.)
  - **Switches, Remotes & Contacts (Receive & Transmit)**:
    - `IT` (Intertechno V1, V3, dimmers, ELRO/PT2262, EV1527 incl. door/window sensors, HomeEasy HE800 & HE_EU)
    - `SD_UT` (all 35 protocols / 54 models: Unitec, SA-434, Novy, CAME, Hörmann, Chilitec, Tedsen, BeSmart, Visivo, Krinner, TR-502MSV, xavax, Atlantic Security, etc.)
- **Transmit & CC1101 Control**:
  - Automatic `switch` and `button` entities for discovered RF outlets and remotes, plus manually configurable switches in the integration options.
  - Actions (services): `signalduino.send_msg`, `signalduino.send_raw`, `signalduino.send_it`, `signalduino.send_sd_ut`, `signalduino.set_cc1101`.
- **Home Assistant Events**:
  - `signalduino_dispatch`: fired for every matched protocol message (`protocol_id`, `clientmodule`, `dmsg`, `rssi`, `raw`).
  - `signalduino_event`: fired for remote / button events.
  - `signalduino_raw` (optional, enable in options): unfiltered raw firmware messages.

## Installation

### Via HACS (Custom Repository)
1. In Home Assistant, go to **HACS** → **Integrations** → menu (`⋮`) → **Custom repositories**.
2. Add `https://github.com/Blowfly69/ha-signalduino` with category **Integration**, then install **SIGNALduino**.
3. Restart Home Assistant.

### Manual
Copy the `custom_components/signalduino` folder into your Home Assistant `<config>/custom_components/signalduino` directory and restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & Services → Add Integration → SIGNALduino**.
2. Choose **USB / Serial** (e.g. `/dev/ttyUSB0`, 57600 baud) or **Network / TCP** (IP/hostname + port 23).
3. The integration automatically probes the firmware version (`V`) and, if present, queries the CC1101 configuration (`C0DnF`, `C3E`, `?`, `CG`).
4. Click **Configure** on the integration entry to set whitelist/blacklist protocol IDs, `longids`, CC1101 `rfmode`, raw events, additional init commands, or manual RF switches (`Name|sendMsg_on|sendMsg_off`, one per line).

## Action (Service) Examples

```yaml
# FHEM sendMsg syntax (Intertechno V1)
action: signalduino.send_msg
data:
  msg: "P3#is0F0F0FFFF0FF#R6"

# Send Intertechno directly by code
action: signalduino.send_it
data:
  code: "0FF00FFF0F 0F F0"
  protocol: "V1"
  command: "on"

# Send an SD_UT remote command
action: signalduino.send_sd_ut
data:
  model: "Chilitec_22640"
  device_code: "AA80"
  button: "on"

# Configure CC1101 transceiver
action: signalduino.set_cc1101
data:
  rfmode: "SlowRF"
  frequency: 433.92
  patable: "5_dBm"
```

## Updating the Protocol Table from FHEM

Whenever new protocols are added upstream in [RFD-FHEM/RFFHEM](https://github.com/RFD-FHEM/RFFHEM), you can regenerate `protocol_data.py` directly from `SD_Protocols/Data.pm`:

```bash
python tools/convert_protocols.py path/to/Data.pm custom_components/signalduino/pysignalduino/protocol_data.py
```
