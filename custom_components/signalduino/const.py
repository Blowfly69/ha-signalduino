"""Constants for the SIGNALduino integration."""

from __future__ import annotations

DOMAIN = "signalduino"

CONF_CONNECTION_TYPE = "connection_type"
CONF_SERIAL_PORT = "serial_port"
CONF_BAUDRATE = "baudrate"
CONF_HOST = "host"
CONF_PORT = "port"

CONF_WHITELIST_IDS = "whitelist_ids"
CONF_BLACKLIST_IDS = "blacklist_ids"
CONF_LONGIDS = "longids"
CONF_FIRE_RAW_EVENTS = "fire_raw_events"
CONF_INIT_COMMANDS = "init_commands"
CONF_RFMODE = "rfmode"
CONF_MANUAL_SWITCHES = "manual_switches"

CONN_SERIAL = "serial"
CONN_TCP = "tcp"

DEFAULT_BAUDRATE = 57600
DEFAULT_TCP_PORT = 23
DEFAULT_RFMODE = "SlowRF"

EVENT_RAW = f"{DOMAIN}_raw"
EVENT_DISPATCH = f"{DOMAIN}_dispatch"
EVENT_DEVICE = f"{DOMAIN}_event"

SIGNAL_NEW_DEVICE = f"{DOMAIN}_new_device_{{entry_id}}"
SIGNAL_UPDATE_DEVICE = f"{DOMAIN}_update_device_{{entry_id}}_{{device_id}}"
SIGNAL_HUB_UPDATE = f"{DOMAIN}_hub_update_{{entry_id}}"

PLATFORMS = ["sensor", "binary_sensor", "switch", "button"]

SERVICE_SEND_MSG = "send_msg"
SERVICE_SEND_RAW = "send_raw"
SERVICE_SEND_IT = "send_it"
SERVICE_SEND_SD_UT = "send_sd_ut"
SERVICE_SET_CC1101 = "set_cc1101"
