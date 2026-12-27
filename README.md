# SIGNALduino für Home Assistant

Home-Assistant-Integration (HACS-kompatibel) für **unmodifizierte** [SIGNALduino / SIGNALESP / SIGNALduino32](https://github.com/RFD-FHEM/SIGNALDuino)-Firmware aus dem FHEM-Projekt ([RFFHEM](https://github.com/RFD-FHEM/RFFHEM)).

Die Arduino-/ESP-Firmware bleibt 100 % unverändert. Diese Integration übernimmt die Aufgaben des FHEM-Host-Moduls (`00_SIGNALduino.pm`, `SD_Protocols.pm`, `SD_CC1101.pm`) sowie der wichtigsten Gerätedecoder.

## Funktionen

- **Verbindung**:
  - **USB / Seriell** (Arduino Nano, Pro Mini, MapleMini, Radino – Standard 57600 Baud)
  - **Netzwerk / TCP** (SIGNALESP, ESP8266, ESP32, `ser2net` – Standard-Port 23)
  - Kompatibler Firmware-Handshake (`XQ` → `V` → `XE`), automatische CC1101-Erkennung, Keepalive (`P` → `OK`) und automatischer Reconnect.
- **Nachrichtenparser**:
  - Vollständige Protokolltabelle aus FHEM (`SD_Protocols/Data.pm` v1.60, 161 Protokolle) für `MS`, `MU`, `MC` (Manchester) und `MN` (xFSK / CC1101).
  - Dekodierung der Firmware-Datenreduktion (`Ms`/`Mu`/`Mo`).
  - Alle 38 Demodulations- und Konvertierungsmethoden aus `SD_Protocols.pm`.
- **Automatische Gerätedecoder**:
  - **Wettersensoren**:
    - `SD_WS` (alle 35 Protokolle: Bresser 5-in-1/6-in-1/7-in-1/Blitz/Pool, TFA, Auriol, EuroChron, Fine Offset / Ecowitt WH2/WH31/WH40/WH51/WH57, Inkbird, Sainlogic, EMOS u. a.)
    - `SD_WS07` (EAS800z, Hama, Mebus, Auriol AFW 2 A1, Eurochron)
    - `Hideki` (Hideki, TFA, Cresta, Bresser Thermo/Hygro, Regen, Wind, UV)
    - `CUL_TCM97001` (TCM, Mebus, GT_WT_02, Prologue, Rubicson, Auriol, KW9010, Ventus W155/W174, PFR_130, ABS700 u. a.)
  - **Steckdosen, Fernbedienungen & Kontakte (Empfang & Senden)**:
    - `IT` (Intertechno V1, V3, Dimmer, ELRO/PT2262, EV1527 inkl. Fensterkontakte, HomeEasy HE800 & HE_EU)
    - `SD_UT` (alle 35 Protokolle / 54 Modelle: Unitec, SA-434, Novy, CAME, Hörmann, Chilitec, Tedsen, BeSmart, Visivo, Krinner, TR-502MSV, xavax, Atlantic Security u. a.)
- **Senden & CC1101-Steuerung**:
  - Automatische `switch`- und `button`-Entitäten für erkannte Funksteckdosen und Fernbedienungen sowie manuell konfigurierbare Schalter in den Optionen.
  - Dienste: `signalduino.send_msg`, `signalduino.send_raw`, `signalduino.send_it`, `signalduino.send_sd_ut`, `signalduino.set_cc1101`.
- **Home-Assistant-Events**:
  - `signalduino_dispatch`: für jede erkannte Protokollnachricht (`protocol_id`, `clientmodule`, `dmsg`, `rssi`, `raw`).
  - `signalduino_event`: für Tasten-/Fernbedienungs-Events.
  - `signalduino_raw` (optional in den Optionen aktivierbar): ungefilterte Rohdaten der Firmware.

## Installation

### Über HACS (Benutzerdefiniertes Repository)
1. Dieses Verzeichnis als Git-Repository veröffentlichen (oder lokal bereitstellen).
2. In Home Assistant → **HACS** → **Integrationen** → Menü (`⋮`) → **Benutzerdefinierte Repositories** → URL als Typ *Integration* hinzufügen und installieren.
3. Home Assistant neu starten.

### Manuell
Den Ordner `custom_components/signalduino` in das Home-Assistant-Verzeichnis `<config>/custom_components/signalduino` kopieren und Home Assistant neu starten.

## Einrichtung

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen → SIGNALduino**.
2. **USB / Seriell** (z. B. `/dev/ttyUSB0`, 57600 Baud) oder **Netzwerk / TCP** (IP + Port 23) wählen.
3. Die Integration fragt automatisch die Firmware-Version (`V`) und ggf. die CC1101-Konfiguration (`C0DnF`, `C3E`, `?`, `CG`) ab.
4. Über **Konfigurieren** lassen sich u. a. Whitelist/Blacklist-IDs, `longids`, CC1101-`rfmode`, Rohdaten-Events und manuelle Funkschalter (`Name|sendMsg_an|sendMsg_aus`, eine Zeile pro Schalter) einstellen.

## Beispiele für Aktionen (Services)

```yaml
# FHEM sendMsg-Syntax (Intertechno V1)
action: signalduino.send_msg
data:
  msg: "P3#is0F0F0FFFF0FF#R6"

# Intertechno direkt per Code schalten
action: signalduino.send_it
data:
  code: "0FF00FFF0F 0F F0"
  protocol: "V1"
  command: "on"

# SD_UT-Fernbedienung senden
action: signalduino.send_sd_ut
data:
  model: "Chilitec_22640"
  device_code: "AA80"
  button: "on"

# CC1101 Frequenz oder RF-Modus wechseln
action: signalduino.set_cc1101
data:
  rfmode: "SlowRF"
  frequency: 433.92
  patable: "5_dBm"
```

## Protokolltabelle aus FHEM aktualisieren

Wenn im FHEM-Projekt (`RFD-FHEM/RFFHEM`) neue Protokolle hinzukommen, kann `protocol_data.py` direkt aus `SD_Protocols/Data.pm` neu erzeugt werden:

```bash
python tools/convert_protocols.py pfad/zu/Data.pm custom_components/signalduino/pysignalduino/protocol_data.py
```
