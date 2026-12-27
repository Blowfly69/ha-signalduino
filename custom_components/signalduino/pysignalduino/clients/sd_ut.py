"""Logical decoder and command builder for FHEM ``14_SD_UT.pm`` (SD_UT).

Universal module for SIGNALduino remote controls, door/window contacts, gate
openers, ceiling fans, LED lights, motorized screens, etc.

Ported faithfully from RFFHEM ``FHEM/14_SD_UT.pm``.
"""

from __future__ import annotations

import re
from typing import Any

from ..protocols import hex_str_to_bin_str
from .base import DecodedDevice, DispatchContext, register

# Protocols handled by SD_UT (mirrors $hash->{Match} in 14_SD_UT.pm).
SUPPORTED_PROTOCOLS: frozenset[str] = frozenset(
    {
        "14",
        "20",
        "20.1",
        "22",
        "24",
        "26",
        "29",
        "30",
        "34",
        "46",
        "56",
        "68",
        "69",
        "76",
        "78",
        "81",
        "83",
        "86",
        "90",
        "91",
        "91.1",
        "92",
        "93",
        "95",
        "97",
        "99",
        "104",
        "105",
        "114",
        "118",
        "121",
        "127",
        "128",
        "130",
        "132",
    }
)

# Model metadata and button tables (1:1 port of %models in 14_SD_UT.pm).
MODELS: dict[str, dict[str, Any]] = {
    "Buttons_five": {
        "buttons": {
            "011111": "1_fan_low_speed",
            "111111": "2_fan_medium_speed",
            "111101": "3_fan_high_speed",
            "101111": "light_on_off",
            "111110": "fan_off",
        },
        "hex_length": (3,),
        "protocol": "P29",
        "typ": "remote",
    },
    "Buttons_six": {
        "buttons": {
            "011111": "1_fan_low_speed",
            "111011": "2_fan_medium_speed",
            "111101": "3_fan_high_speed",
            "111110": "fan_off",
            "101111": "light_on_off",
            "110111": "light_dimm",
        },
        "hex_length": (3,),
        "protocol": "P29",
        "typ": "remote",
    },
    "CAME_TOP_432EV": {
        "buttons": {
            "1110": "left_button",
            "1101": "right_button",
        },
        "hex_length": (3,),
        "protocol": "P86",
        "typ": "remote",
    },
    "Chilitec_22640": {
        "buttons": {
            "0010": "brightness_minus",
            "0100": "power_off",
            "0110": "flickering_fast",
            "1000": "power_on",
            "1010": "flickering_slowly",
            "1100": "brightness_plus",
        },
        "hex_length": (5,),
        "protocol": "P14",
        "typ": "remote",
    },
    "HS1_868_BS": {
        "buttons": {"0": "send"},
        "hex_length": (11,),
        "protocol": "P69",
        "typ": "remote",
    },
    "HSM4": {
        "buttons": {
            "0111": "button_1",
            "1011": "button_2",
            "1110": "button_3",
            "1101": "button_4",
        },
        "hex_length": (11,),
        "protocol": "P69",
        "typ": "remote",
    },
    "Krinner_LUMIX": {
        "buttons": {
            "0000": "off",
            "0001": "on",
        },
        "hex_length": (8,),
        "protocol": "P92",
        "typ": "remote",
    },
    "OR28V": {
        "buttons": {
            "000000": "volume_mute",
            "000010": "power",
            "000100": "tv_guide",
            "001000": "volume_minus",
            "001001": "volume_plus",
            "001011": "channel_plus",
            "001100": "channel_minus",
            "001101": "1",
            "001110": "2",
            "001111": "3",
            "010000": "4",
            "010001": "5",
            "010010": "6",
            "010011": "7",
            "010100": "8",
            "010101": "9",
            "010110": "T",
            "010111": "0",
            "011000": "tv_record",
            "011010": "arrow_up",
            "011011": "menu",
            "011100": "tv_play",
            "011101": "arrow_left",
            "011110": "ok",
            "011111": "arrow_right",
            "100000": "back",
            "100001": "video_back",
            "100010": "arrow_down",
            "100011": "video_forward",
            "100100": "video_rewind",
            "100101": "video_play",
            "100110": "video_fastforward",
            "100111": "video_record",
            "101000": "video_stop",
            "101001": "video_pause",
            "101111": "info",
            "110000": "clear",
            "110001": "tv_list",
            "110010": "color_red",
            "110011": "color_green",
            "110100": "color_yellow",
            "110101": "color_blue",
            "110110": "enter",
            "110111": "*",
            "111000": "#",
        },
        "hex_length": (5,),
        "protocol": "P68",
        "typ": "remote",
    },
    "Novy_840029": {
        "buttons": {
            "0100": "novy",
            "0101": "speed_plus",
            "0110": "speed_minus",
            "0111010001": "light_on_off",
            "0111010011": "power_on_off",
        },
        "hex_length": (3, 5),
        "protocol": "P86",
        "typ": "remote",
    },
    "Novy_840039": {
        "buttons": {
            "0101": "fan_plus",
            "0110": "fan_minus",
            "0110011010": "fan_right",
            "0110011101": "fan_left",
            "0110110011": "cooking_light_dim_minus",
            "0110110100": "cooking_light_off",
            "0110110101": "cooking_light_dim_plus",
            "0110110110": "cooking_light_on",
            "0110111011": "ambient_light_dim_minus",
            "0110111100": "ambient_light_off",
            "0110111101": "ambient_light_dim_plus",
            "0110111110": "ambient_light_on",
            "0111001000": "reset_clean_led",
            "0111001011": "cooking_light_warm",
            "0111001101": "ambient_light_warm",
            "0111001110": "cooking_light_cold",
            "0111010011": "power_on_off",
            "0111010110": "ambient_light_cold",
        },
        "hex_length": (3, 5),
        "protocol": "P86",
        "typ": "remote",
    },
    "QUIGG_DMV": {
        "buttons": {
            "11101110": "Ch1_on",
            "11111111": "Ch1_off",
            "01101100": "Ch2_on",
            "01111101": "Ch2_off",
            "10101111": "Ch3_on",
            "10111110": "Ch3_off",
            "00101101": "Ch4_on",
            "00111100": "Ch4_off",
            "00001111": "Master_on",
            "00011110": "Master_off",
            "00010100": "Unknown_up",
            "00000101": "Unknown_down",
        },
        "hex_length": (5,),
        "protocol": "P34",
        "typ": "remote",
    },
    "xavax": {
        "buttons": {
            "10000111": "Ch1_on",
            "01111000": "Ch1_off",
            "01001011": "Ch2_on",
            "10110100": "Ch2_off",
            "11000011": "Ch3_on",
            "00111100": "Ch3_off",
            "00101101": "Ch4_on",
            "11010010": "Ch4_off",
            "10100101": "Master_on",
            "01011010": "Master_off",
        },
        "hex_length": (10,),
        "protocol": "P26",
        "typ": "remote",
    },
    "TR_502MSV": {
        "buttons": {
            "11101110": "Ch1_on",
            "11111111": "Ch1_off",
            "01101100": "Ch2_on",
            "01111101": "Ch2_off",
            "10101111": "Ch3_on",
            "10111110": "Ch3_off",
            "00101101": "Ch4_on",
            "00111100": "Ch4_off",
            "00001111": "Master_on",
            "00011110": "Master_off",
            "00010100": "dim_up",
            "00000101": "dim_down",
            "11110101": "Ch1_dim_up",
            "11100100": "Ch1_dim_down",
            "01110111": "Ch2_dim_up",
            "01100110": "Ch2_dim_down",
            "10110100": "Ch3_dim_up",
            "10100101": "Ch3_dim_down",
            "00110110": "Ch4_dim_up",
            "00100111": "Ch4_dim_down",
        },
        "hex_length": (5,),
        "protocol": "P34",
        "typ": "remote",
    },
    "RH787T": {
        "buttons": {
            "110111": "1_fan_minimum_speed",
            "110101": "2_fan_low_speed",
            "101111": "3_fan_medium_low_speed",
            "100111": "4_fan_medium_speed",
            "011101": "5_fan_medium_high_speed",
            "011111": "6_fan_high_speed",
            "111011": "fan_direction",
            "111101": "fan_off",
            "111110": "light_on_off",
            "101101": "set",
        },
        "hex_length": (3,),
        "protocol": "P83",
        "typ": "remote",
    },
    "BeEasy_TX": {
        "buttons": {
            "01": "down",
            "10": "up",
        },
        "hex_length": (3,),
        "protocol": "P83",
        "typ": "remote",
    },
    "TR60C1": {
        "buttons": {
            "111110000000": "light_off_fan_off",
            "110110000000": "light_off_fan_1",
            "001110000000": "light_off_fan_2",
            "101110000000": "light_off_fan_3",
            "011110000000": "light_off_fan_4",
            "111110001111": "light_on_fan_off",
            "110110001111": "light_on_fan_1",
            "001110001111": "light_on_fan_2",
            "101110001111": "light_on_fan_3",
            "011110001111": "light_on_fan_4",
        },
        "hex_length": (4,),
        "protocol": "P104",
        "typ": "remote",
    },
    "SA_434_1_mini": {
        "buttons": {"0": "send"},
        "hex_length": (3,),
        "protocol": "P81",
        "typ": "remote",
    },
    "Techmar": {
        "buttons": {
            "00001001": "Group_1_on",
            "00001010": "Group_1_off",
            "00001111": "Group_2_on",
            "00010000": "Group_2_off",
            "00000101": "Group_3_on",
            "00000110": "Group_3_off",
            "00001011": "Group_4_on",
            "00001100": "Group_4_off",
            "00010001": "Group_5_on",
            "00010010": "Group_5_off",
            "00001101": "Group_6_on",
            "00001110": "Group_6_off",
            "00000111": "Group_7_on",
            "00001000": "Group_7_off",
            "00000001": "Group_8_on",
            "00000010": "Group_8_off",
            "00000011": "Group_9_on",
            "00000100": "Group_9_off",
            "00010011": "All_on",
            "00010100": "All_off",
        },
        "hex_length": (13,),
        "protocol": "P95",
        "typ": "remote",
    },
    "Tedsen_SKX1xx": {
        "buttons": {"1100": "Button_1"},
        "hex_length": (5,),
        "protocol": "P46",
        "typ": "remote",
    },
    "Tedsen_SKX2xx": {
        "buttons": {
            "1000": "Button_1",
            "1010": "Button_2",
        },
        "hex_length": (5,),
        "protocol": "P46",
        "typ": "remote",
    },
    "Tedsen_SKX4xx": {
        "buttons": {
            "1000": "Button_1",
            "1010": "Button_2",
            "0000": "Button_3",
            "0010": "Button_4",
        },
        "hex_length": (5,),
        "protocol": "P46",
        "typ": "remote",
    },
    "Tedsen_SKX6xx": {
        "buttons": {
            "1000": "Button_1",
            "1010": "Button_2",
            "0000": "Button_3",
            "0010": "Button_4",
            "1110": "Button_5",
            "1011": "Button_6",
        },
        "hex_length": (5,),
        "protocol": "P46",
        "typ": "remote",
    },
    "Unitec_47031": {
        "buttons": {},
        "hex_length": (3,),
        "protocol": "P30",
        "typ": "switch",
    },
    "LED_XM21_0": {
        "buttons": {
            "1100": "off",
            "11111111": "on",
        },
        "hex_length": (15, 16),
        "protocol": "P76",
        "typ": "remote",
    },
    "SF01_01319004": {
        "buttons": {
            "1100": "plus",
            "1010": "minus",
            "1101": "interval",
            "1110": "light_on_off",
            "1001": "delay",
        },
        "hex_length": (5,),
        "protocol": "P86",
        "typ": "remote",
    },
    "SF01_01319004_Typ2": {
        "buttons": {
            "0100": "plus",
            "0010": "minus",
            "0101": "interval",
            "0110": "light_on_off",
            "0001": "delay",
        },
        "hex_length": (5,),
        "protocol": "P86",
        "typ": "remote",
    },
    "KL_RF01": {
        "buttons": {
            "0001": "light_color_cold_white",
            "0010": "night_mode",
            "0100": "on",
            "0110": "alternating_full_luminosity",
            "1000": "full_brightness",
            "1001": "off",
            "1010": "light_color_warm_white",
            "1100": "dimdown",
            "1110": "dimup",
        },
        "hex_length": (9,),
        "protocol": "P93",
        "typ": "remote",
    },
    "MD_2003R": {
        "buttons": {},
        "hex_length": (9,),
        "protocol": "P91",
        "typ": "gas",
    },
    "MD_210R": {
        "buttons": {},
        "hex_length": (9,),
        "protocol": "P91",
        "typ": "switch",
    },
    "MD_2018R": {
        "buttons": {},
        "hex_length": (9,),
        "protocol": "P91",
        "typ": "vibration",
    },
    "RC_10": {
        "buttons": {"1": "on", "0": "off"},
        "channels": {
            "111": "A",
            "110": "B",
            "101": "C",
            "011": "D",
            "010": "all",
            "100": "all",
        },
        "hex_length": (9,),
        "protocol": "P90",
        "typ": "remote",
    },
    "RCnoName20": {
        "buttons": {
            "000010001111000": "plus",
            "000000101000100": "minus",
            "000001010000100": "off",
            "000100011011000": "on",
        },
        "hex_length": (8,),
        "protocol": "P20",
        "typ": "remote",
    },
    "RCnoName20_09": {
        "buttons": {
            "00001000": "light_on_off",
            "00000010": "fan_low",
            "00000011": "fan_med",
            "00001001": "fan_high",
            "00000110": "fan_stop",
            "00000001": "time_1h",
            "00000111": "time_2h",
            "00000101": "time_4h",
            "00001010": "time_8h",
        },
        "hex_length": (8,),
        "protocol": "P20",
        "typ": "remote",
    },
    "RCnoName20_10": {
        "buttons": {
            "00011110": "light_on",
            "00010110": "light_off",
            "00010101": "fan_low",
            "00011111": "fan_mid",
            "00010100": "fan_high",
            "00010010": "fan_stop",
            "00010011": "fan_natural",
            "00011101": "time_1h",
            "00010001": "time_2h",
            "00011001": "time_4h",
        },
        "hex_length": (8,),
        "protocol": "P20",
        "typ": "remote",
    },
    "RCnoName20_15": {
        "buttons": {
            "00110": "all_off",
            "01000": "light_on_off",
            "10000": "fan_1",
            "10010": "fan_2",
            "11100": "fan_3",
            "01010": "fan_4",
            "01111": "fan_5",
            "01100": "fan_6",
            "10110": "fan_off",
            "00100": "fan_forward",
            "10001": "fan_reverse",
            "10101": "fan_natural",
            "00010": "time_1h",
            "01001": "time_2h",
            "11001": "time_4h",
        },
        "hex_length": (8,),
        "protocol": "P20",
        "typ": "remote",
    },
    "RCnoName127": {
        "buttons": {
            "00110111": "fan_off",
            "00001011": "fan_1",
            "00011011": "fan_2",
            "00101011": "fan_3",
            "00111011": "fan_4",
            "01001010": "fan_5",
            "01011010": "fan_6",
            "01101010": "fan_direction",
            "01111010": "fan_natural",
            "10100101": "light_on_off",
            "10110101": "time_1h",
            "11100100": "time_2h",
            "11000100": "time_4h",
            "01010110": "time_8h",
        },
        "hex_length": (8,),
        "protocol": "P127",
        "typ": "remote",
    },
    "RCnoName128": {
        "buttons": {
            "11110111": "fan_on_off",
            "11110100": "fan_slower",
            "11111010": "fan_faster",
            "11111110": "button_left",
            "11111100": "button_right",
            "11111000": "paddle_left",
            "11110110": "paddle_right",
            "11110001": "fan_direction",
            "11110010": "time_1h",
            "11110000": "time_2h",
            "11101111": "time_4h",
            "11101101": "time_8h",
        },
        "hex_length": (6,),
        "protocol": "P128",
        "typ": "remote",
    },
    "CREATE_6601TL": {
        "buttons": {
            "11110111": "fan_on_off",
            "11110100": "fan_slower",
            "11111010": "fan_faster",
            "11111110": "light_on_off",
            "11111100": "light_cold_warm",
            "11111000": "light_darker",
            "11110110": "light_brighter",
            "11110001": "fan_direction",
            "11110010": "time_1h",
            "11110000": "time_2h",
            "11101111": "time_4h",
            "11101101": "time_8h",
        },
        "hex_length": (6,),
        "protocol": "P130",
        "typ": "remote",
    },
    "Lumention_RFSETCCT": {
        "buttons": {
            "11111110": "on",
            "11111100": "off",
            "11111010": "dim_up",
            "11110100": "dim_down",
            "11111000": "cct_down",
            "11110110": "cct_up",
            "11110111": "bright_100",
            "11110010": "bright_step",
            "11110000": "bright_5",
            "11110001": "group_a",
            "11101111": "group_b",
            "11101101": "group_c",
        },
        "hex_length": (6,),
        "protocol": "P130",
        "typ": "remote",
    },
    "CREATE_6601L": {
        "buttons": {
            "0101": "fan_on_off",
            "0010": "fan_1",
            "1000": "fan_2,fan_direction",
            "0110": "fan_3",
            "0011": "fan_4",
            "0100": "fan_5,beeper_on_off",
            "1010": "fan_6",
            "1001": "light_on_off",
            "1110": "light_color",
            "1011": "time_1h",
            "0111": "time_2h",
            "0001": "time_4h",
        },
        "hex_length": (8,),
        "protocol": "P20",
        "typ": "remote",
    },
    "DC_1961_TG": {
        "buttons": {
            "10100111": "fan_off",
            "10100001": "fan_1",
            "10100010": "fan_2",
            "10100011": "fan_3",
            "10100100": "fan_4",
            "10100101": "fan_5",
            "10100110": "fan_6",
            "10101001": "fan_direction",
            "10101000": "light_on_off",
            "10101011": "time_2h",
            "10101100": "time_4h",
            "10101101": "time_8h",
        },
        "hex_length": (8,),
        "protocol": "P20",
        "typ": "remote",
    },
    "Momento": {
        "buttons": {
            "0001": "power",
            "0010": "play/pause",
            "0011": "back",
            "0100": "up",
            "0101": "menu",
            "0110": "left",
            "0111": "ok",
            "1000": "right",
            "1001": "down",
            "1010": "info",
            "1011": "mode",
            "1100": "help",
        },
        "hex_length": (10,),
        "protocol": "P97",
        "typ": "remote",
    },
    "Navaris": {
        "buttons": {"0": "send"},
        "hex_length": (6,),
        "protocol": "P99",
        "typ": "remote",
    },
    "BF_301": {
        "buttons": {
            "1000": "down",
            "1010": "stop",
            "0011": "up",
            "0010": "confirm",
            "0100": "limit",
            "0001": "direction",
        },
        "hex_length": (10,),
        "protocol": "P105",
        "typ": "remote",
    },
    "AC114_01B": {
        "buttons": {
            "00001011": "up",
            "00100011": "stop",
            "01000011": "down",
            "01010011": "program",
        },
        "hex_length": (17,),
        "protocol": "P56",
        "typ": "remote",
    },
    "Visivo": {
        "buttons": {
            "00000010": "up",
            "00001000": "stop",
            "00000100": "down",
        },
        "hex_length": (14,),
        "protocol": "P24",
        "typ": "remote",
    },
    "BeSmart_S4": {
        "buttons": {
            "10001000": "level_up",
            "10000100": "level_down",
            "10010000": "light_toggle",
            "10000001": "5min_boost",
        },
        "hex_length": (5,),
        "protocol": "P78",
        "typ": "remote",
    },
    "TR401": {
        "buttons": {"0": "on", "1": "off"},
        "ch_from_bits": {"001": "1", "011": "2", "101": "3", "110": "4"},
        "ch_to_bits": {"1": "001", "2": "011", "3": "101", "4": "110"},
        "hex_length": (3,),
        "protocol": "P114",
        "typ": "remote",
    },
    "TC6861": {
        "buttons": {"0000": "off", "0011": "on"},
        "ch_from_bits": {"01111110": "1", "01111111": "2", "10000000": "3"},
        "ch_to_bits": {"1": "01111110", "2": "01111111", "3": "10000000"},
        "hex_length": (6,),
        "protocol": "P121",
        "typ": "remote",
    },
    "Meikee_24": {
        "buttons": {
            "00000000": "learn",
            "00000001": "off",
            "00000010": "on",
            "00000011": "mode_flash",
            "00000100": "brightness/speed_up",
            "00000101": "brightness/speed_down",
            "00000110": "mode_strobe",
            "00000111": "static_2000K",
            "00001000": "static_4500K",
            "00001001": "mode_fade",
            "00001010": "switch_4500K/2000K",
            "00001011": "static_mixed_white",
            "00001100": "mode_smooth",
            "00001101": "time_4h",
            "00001110": "time_6h",
            "00001111": "time_12h",
            "00010000": "static_red",
            "00010001": "static_green",
            "00010010": "static_blue",
            "00010011": "mixed_red",
            "00010100": "mixed_cyan",
            "00010101": "mixed_orange",
            "00010110": "mixed_yellow",
            "00010111": "mixed_green",
            "00011000": "mixed_purple",
        },
        "hex_length": (6, 7),
        "protocol": "P118",
        "typ": "remote",
    },
    "Meikee_21": {
        "buttons": {
            "00000000": "learn",
            "00000001": "on",
            "00000010": "brightness_down",
            "00000011": "brightness_up",
            "00000100": "off",
            "00000101": "mode_flash",
            "00000110": "mode_smooth",
            "00000111": "time_2h",
            "00001000": "time_4h",
            "00001001": "time_6h",
            "00001010": "static_red",
            "00001011": "static_green",
            "00001100": "static_blue",
            "00001101": "mixed_red",
            "00001110": "static_mixed_white",
            "00001111": "mixed_blue",
            "00010000": "mixed_orange",
            "00010001": "mixed_light_blue",
            "00010010": "mixed_dark_blue",
            "00010011": "mixed_yellow",
            "00010100": "mixed_turquoise",
            "00010101": "mixed_purple",
        },
        "hex_length": (6, 7),
        "protocol": "P118",
        "typ": "remote",
    },
    "RCnoName130": {
        "buttons": {
            "11111110": "on_off",
            "11110101": "color_plus",
            "11110010": "color_minus",
            "11110000": "brightness_minus",
            "11110011": "brightness_plus",
            "11110111": "demo",
            "11110100": "mode_minus",
            "11111010": "mode_plus",
            "11110110": "speed_plus",
            "11111000": "speed_minus",
        },
        "hex_length": (6,),
        "protocol": "P130",
        "typ": "remote",
    },
    "Hamulight_AB": {
        "buttons": {
            "01011111": "on_off",
            "01010101": "dim_1",
            "01010110": "dim_2",
            "01010000": "dim_3",
            "01011001": "dim_4",
        },
        "hex_length": (8,),
        "protocol": "P22",
        "typ": "remote",
    },
    "HA_HX2": {
        "buttons": {
            "10101100": "off",
            "10101010": "on",
        },
        "hex_length": (6,),
        "protocol": "P132",
        "typ": "remote",
    },
}

_BIN_TO_TRISTATE = {"00": "0", "10": "F", "11": "1"}
_TRISTATE_TO_BIN = {"0": "00", "F": "10", "1": "11"}

_DMSG_RE = re.compile(r"^[uUP](\d+(?:\.\d+)?)#([0-9A-Fa-f]+)$")
_CREATE_6601L_HIGH_RC_CMDS = frozenset({"fan_5", "fan_6", "fan_direction", "time_2h"})


def bin_to_tristate(bits: str) -> str | None:
    """Convert pairs of bits to tristate ('00'->'0', '10'->'F', '11'->'1')."""
    if len(bits) % 2 != 0:
        return None
    out: list[str] = []
    for i in range(0, len(bits), 2):
        sym = _BIN_TO_TRISTATE.get(bits[i : i + 2])
        if sym is None:
            return None
        out.append(sym)
    return "".join(out)


def tristate_to_bin(tristate: str) -> str | None:
    """Convert tristate string ('0', 'F', '1') to bit string."""
    out: list[str] = []
    for ch in tristate.upper():
        pair = _TRISTATE_TO_BIN.get(ch)
        if pair is None:
            return None
        out.append(pair)
    return "".join(out)


def _invert_bits(bits: str) -> str:
    return bits.translate(str.maketrans("01", "10"))


def _bits_to_switch_text(bits: str, *, one_is_on: bool) -> str:
    on_str = "on" if one_is_on else "off"
    off_str = "off" if one_is_on else "on"
    return "|".join(on_str if b == "1" else off_str for b in bits)


def _format_frequency_suffix(ut_frequency: float | None) -> str:
    if ut_frequency is None:
        return ""
    f = ut_frequency / 26.0 * 65536.0
    f2 = int(f / 65536.0)
    f1 = int(int(f % 65536.0) / 256.0)
    f0 = int(f % 256.0)
    return f"#F{f2:02x}{f1:02x}{f0:02x}"


def _p20_xor_nibble(bits28: str) -> str:
    xor = 10
    for i in range(0, 28, 4):
        xor ^= int(bits28[i : i + 4], 2)
    return f"{xor:04b}"


def build_hamulight_dim_command(
    device_code: str, level: int, repeats: int = 10
) -> str:
    """Build FHEM sendMsg for ``Hamulight_AB`` ``dim <5..100>``."""
    if not 5 <= level <= 100:
        raise ValueError("Hamulight_AB dim level must be in 5..100")
    adr = format(int(device_code, 16), "016b")
    dim_val = round(level * 1.17 + 170)
    if dim_val > 254:
        dim_val -= 127
    cmd_bits = f"{dim_val:08b}"
    payload = adr + cmd_bits
    chk = (sum(int(payload[i : i + 8], 2) for i in range(0, 24, 8)) - 83) & 0xFF
    return f"P22#{payload}{chk:08b}#R{repeats}"


def build_send_commands(
    model: str,
    device_code: str,
    repeats: int = 5,
    *,
    rolling_code: int = 0,
    ut_clock: int | None = None,
    ut_frequency: float | None = None,
    rc10_n4: str = "",
    rc10_n5_8_on: str = "",
    rc10_n5_8_off: str = "",
) -> dict[str, str]:
    """Build FHEM ``sendMsg`` commands for ``model`` and ``device_code``.

    Returns a mapping ``{command_name: "P<proto>#<bits>#R<repeats>..."}``
    mirroring ``SD_UT_Set`` in ``14_SD_UT.pm``.  Returns ``{}`` for
    receive-only sensors or invalid inputs.
    """
    spec = MODELS.get(model)
    if spec is None or spec["typ"] != "remote":
        return {}

    proto: str = spec["protocol"]
    buttons: dict[str, str] = spec["buttons"]
    freq_suffix = _format_frequency_suffix(ut_frequency)
    clock_val = ut_clock
    if model == "Novy_840039" and clock_val is None:
        clock_val = 375
    clock_suffix = f"#C{clock_val}" if clock_val is not None else ""
    tail_suffix = f"{clock_suffix}{freq_suffix}"

    try:
        # Single-button remotes
        if model == "SA_434_1_mini":
            adr = format(int(device_code, 16), "012b")
            return {"send": f"{proto}#{adr}#R{repeats}{tail_suffix}"}
        if model == "HS1_868_BS":
            adr = format(int(device_code, 16), "036b")
            return {"send": f"{proto}#00000000{adr}#R{repeats}{tail_suffix}"}
        if model == "Navaris":
            adr = format(int(device_code, 16), "024b")
            return {"send": f"{proto}#{adr}#R{repeats}{tail_suffix}"}

        # RC_10 requires learned readings (x_n4, x_n5-8_on, x_n5-8_off)
        if model == "RC_10":
            if not (rc10_n4 and rc10_n5_8_on and rc10_n5_8_off):
                return {}
            adr = format(int(device_code[:4], 16), "016b")
            return {
                "on": f"{proto}#{adr}{rc10_n4}{rc10_n5_8_on}1#R{repeats}{tail_suffix}",
                "off": f"{proto}#{adr}{rc10_n4}{rc10_n5_8_off}0#R{repeats}{tail_suffix}",
            }

        commands: dict[str, str] = {}

        # Expand button entries (CREATE_6601L has comma-separated dual names)
        entries: list[tuple[str, str]] = []
        for bits, name in buttons.items():
            if model == "CREATE_6601L" and "," in name:
                for sub_name in name.split(","):
                    entries.append((bits, sub_name))
            else:
                entries.append((bits, name))

        for btn_bits, cmd in entries:
            msg: str | None = None

            if model == "RH787T":
                adr = format(int(device_code, 16), "04b")
                msg = f"{proto}#0{adr}1{btn_bits}#R{repeats}"

            elif model == "BeEasy_TX":
                adr = format(int(device_code, 16), "012b")[:10]
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model == "TR60C1":
                adr = format(int(device_code, 16), "04b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model in ("Buttons_five", "Buttons_six"):
                adr = format(int(device_code, 16), "04b")
                msg = f"{proto}#{btn_bits}11{adr}#R{repeats}"

            elif model in ("Tedsen_SKX1xx", "Tedsen_SKX2xx", "Tedsen_SKX4xx", "Tedsen_SKX6xx"):
                adr_ts = tristate_to_bin(device_code)
                if adr_ts is None:
                    return {}
                msg = f"{proto}#{adr_ts}{btn_bits}#R{repeats}"

            elif model in ("QUIGG_DMV", "TR_502MSV"):
                adr = format(int(device_code, 16), "012b")
                msg = f"{proto}#{adr}{btn_bits}P#R{repeats}"

            elif model in ("Novy_840029", "Novy_840039", "CAME_TOP_432EV"):
                adr = format(int(device_code, 16), "08b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model in ("SF01_01319004", "SF01_01319004_Typ2"):
                adr = format(int(device_code, 16), "016b")[:14]
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model == "HSM4":
                adr = format(int(device_code, 16), "028b")
                msg = f"{proto}#00000000{adr}{btn_bits}1100#R{repeats}"

            elif model == "Chilitec_22640":
                adr = format(int(device_code, 16), "016b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model == "LED_XM21_0":
                adr = format(int(device_code, 16), "056b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model == "Krinner_LUMIX":
                adr = format(int(device_code, 16), "028b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model == "KL_RF01":
                adr = format(int(device_code, 16), "016b")
                inv = _invert_bits(btn_bits)
                msg = f"{proto}#{adr}{btn_bits}0000{inv}11110#R{repeats}"

            elif model == "Techmar":
                adr = format(int(device_code, 16), "032b")
                inv = _invert_bits(btn_bits)
                msg = f"{proto}#{adr}{btn_bits}{inv}00#R{repeats}"

            elif model == "OR28V":
                adr_num = int(device_code) - 1
                if not 0 <= adr_num <= 15:
                    return {}
                btn_val = int(btn_bits, 2)
                checksum = (adr_num * 16 + btn_val + 85) & 0x7F
                bit0 = "1" if cmd == "power" else "0"
                bit8 = bit0 if btn_val > 42 else ("1" if bit0 == "0" else "0")
                msg = (
                    f"{proto}#{bit0}{checksum:07b}{bit8}0"
                    f"{btn_bits}{adr_num:04b}#R{repeats}"
                )

            elif model == "Momento":
                adr = format(int(device_code, 16), "028b")
                full_hex = device_code.zfill(7) + format(int(btn_bits, 2), "X")
                chk = (
                    int(full_hex[0:2], 16)
                    + int(full_hex[2:4], 16)
                    + int(full_hex[4:6], 16)
                    + int(full_hex[6:8], 16)
                ) & 0xFF
                msg = f"{proto}#{adr}{btn_bits}{chk:08b}#R{repeats}"

            elif model == "xavax":
                adr = format(int(device_code, 16), "016b")
                inv = _invert_bits(adr)
                msg = f"{proto}#{adr}{inv}{btn_bits}0P#R{repeats}"

            elif model == "BF_301":
                adr = format(int(device_code, 16), "016b")
                payload = f"{adr}1000{btn_bits}10000011"
                s = sum(int(payload[i : i + 8][::-1], 2) for i in range(0, 32, 8))
                chk = (257 - (s & 0xFF)) & 0xFF
                chk_bits = f"{chk:08b}"[::-1]
                msg = f"{proto}#{payload}{chk_bits}#R{repeats}"

            elif model == "AC114_01B":
                adr = format(int(device_code, 16), "024b")
                payload = f"10100011{adr}0000000100000000{btn_bits}"
                chk = (93 + sum(int(payload[i : i + 8], 2) for i in range(0, 56, 8))) & 0xFF
                msg = f"{proto}#{payload}{chk:08b}1P#R{repeats}"

            elif model == "Visivo":
                adr = format(int(device_code, 16), "024b")
                payload = f"10011111{adr}{btn_bits}"
                chk = (97 + sum(int(payload[i : i + 8], 2) for i in range(0, 40, 8))) & 0xFF
                msg = f"{proto}#{payload}{chk:08b}00010000#R{repeats}"

            elif model == "BeSmart_S4":
                adr = format(int(device_code, 16), "012b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model == "TR401":
                hc_str, ch_str = device_code.split("_", 1)
                ch_bits = spec["ch_to_bits"].get(ch_str)
                if ch_bits is None:
                    return {}
                msg = f"{proto}#{btn_bits}{ch_bits}{int(hc_str):03b}11111#R{repeats}"

            elif model == "TC6861":
                hc_str, ch_str = device_code.split("_", 1)
                ch_bits = spec["ch_to_bits"].get(ch_str)
                if ch_bits is None:
                    return {}
                msg = f"{proto}#P{btn_bits}{int(hc_str, 16):012b}{ch_bits}#R{repeats}"

            elif model == "Hamulight_AB":
                adr = format(int(device_code, 16), "016b")
                payload = adr + btn_bits
                chk = (sum(int(payload[i : i + 8], 2) for i in range(0, 24, 8)) - 83) & 0xFF
                # FHEM hardcodes #R10 for Hamulight_AB
                msg = f"{proto}#{payload}{chk:08b}#R10"

            elif model in (
                "RCnoName20",
                "Meikee_21",
                "Meikee_24",
                "RCnoName128",
                "CREATE_6601TL",
                "Lumention_RFSETCCT",
                "RCnoName130",
                "HA_HX2",
            ):
                adr = format(int(device_code, 16), "016b")
                msg = f"{proto}#{adr}{btn_bits}#R{repeats}"

            elif model in ("RCnoName20_09", "RCnoName20_10", "DC_1961_TG"):
                adr = format(int(device_code, 16), "016b")
                rc = rolling_code + 1
                if rc > 7:
                    rc -= 8
                if rc > 7:
                    rc = 0
                payload = f"{adr}{btn_bits}{rc:04b}"
                msg = f"{proto}#{payload}{_p20_xor_nibble(payload)}#R{repeats}"

            elif model == "CREATE_6601L":
                adr = format(int(device_code, 16), "020b")
                rc = rolling_code + 1
                if cmd in _CREATE_6601L_HIGH_RC_CMDS:
                    if rc < 8:
                        rc += 8
                    if rc > 15:
                        rc = 8
                else:
                    if rc > 7:
                        rc -= 8
                    if rc > 7:
                        rc = 0
                payload = f"{adr}{btn_bits}{rc:04b}"
                msg = f"{proto}#{payload}{_p20_xor_nibble(payload)}#R{repeats}"

            elif model == "RCnoName20_15":
                adr = format(int(device_code, 16), "020b")
                rc = rolling_code + 1
                if rc > 7:
                    rc -= 8
                if rc > 7:
                    rc = 0
                payload = f"{adr}{btn_bits}{rc:03b}"
                msg = f"{proto}#{payload}{_p20_xor_nibble(payload)}#R{repeats}"

            elif model == "RCnoName127":
                adr = format(int(device_code, 16), "020b")
                inv2 = "1" if btn_bits[2] == "0" else "0"
                inv3 = "1" if btn_bits[3] == "0" else "0"
                msg = f"{proto}#{adr}{btn_bits}{inv2}{inv3}#R{repeats}"

            if msg is not None:
                commands[cmd] = msg + tail_suffix

        return commands
    except (ValueError, IndexError, KeyError):
        return {}


def _make_remote_device(
    model: str,
    device_code: str,
    state: str,
    protocol: str,
    dmsg: str,
    extra_readings: dict[str, Any] | None = None,
    *,
    rolling_code: int = 0,
    rc10_n4: str = "",
    rc10_n5_8_on: str = "",
    rc10_n5_8_off: str = "",
) -> DecodedDevice:
    readings: dict[str, Any] = {
        "state": state,
        "button": state,
        "device_code": device_code,
    }
    if extra_readings:
        readings.update(extra_readings)
    commands = build_send_commands(
        model,
        device_code,
        rolling_code=rolling_code,
        rc10_n4=rc10_n4,
        rc10_n5_8_on=rc10_n5_8_on,
        rc10_n5_8_off=rc10_n5_8_off,
    )
    return DecodedDevice(
        module="SD_UT",
        device_id=f"{model}_{device_code}",
        model=model,
        readings=readings,
        protocol_id=protocol,
        dmsg=dmsg,
        commands=commands,
        event=state,
    )


def _decode_p14(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 5:
        return []
    state = MODELS["Chilitec_22640"]["buttons"].get(bit_data[16:20])
    if state is None:
        return []
    device_code = raw_data[0:4]
    return [_make_remote_device("Chilitec_22640", device_code, state, protocol, dmsg)]


def _decode_p20(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 8:
        return []

    # RCnoName20 (4-button diesel heating remote, no XOR check)
    btn15 = bit_data[16:31]
    state = MODELS["RCnoName20"]["buttons"].get(btn15)
    if state is not None:
        return [_make_remote_device("RCnoName20", raw_data[0:4], state, protocol, dmsg)]

    # XOR check across all 8 nibbles must equal 10 (0xA)
    xor = 0
    for ch in raw_data:
        xor ^= int(ch, 16)
    if xor != 10:
        return []

    btn8 = bit_data[16:24]
    rc4 = int(raw_data[6], 16)

    if rc4 < 8:
        for model in ("RCnoName20_09", "RCnoName20_10", "DC_1961_TG"):
            state = MODELS[model]["buttons"].get(btn8)
            if state is not None:
                return [
                    _make_remote_device(
                        model,
                        raw_data[0:4],
                        state,
                        protocol,
                        dmsg,
                        {"rolling_code": rc4},
                        rolling_code=rc4,
                    )
                ]

    btn4 = bit_data[20:24]
    state = MODELS["CREATE_6601L"]["buttons"].get(btn4)
    if state is not None:
        if state == "fan_5,beeper_on_off":
            state = "beeper_on_off" if rc4 < 8 else "fan_5"
        elif state == "fan_2,fan_direction":
            state = "fan_2" if rc4 < 8 else "fan_direction"
        return [
            _make_remote_device(
                "CREATE_6601L",
                raw_data[0:5],
                state,
                protocol,
                dmsg,
                {"rolling_code": rc4},
                rolling_code=rc4,
            )
        ]

    btn5 = bit_data[20:25]
    state = MODELS["RCnoName20_15"]["buttons"].get(btn5)
    if state is not None:
        rc3 = int(bit_data[25:28], 2)
        return [
            _make_remote_device(
                "RCnoName20_15",
                raw_data[0:5],
                state,
                protocol,
                dmsg,
                {"rolling_code": rc3},
                rolling_code=rc3,
            )
        ]

    return []


def _decode_p22(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 8:
        return []
    chk = (
        int(raw_data[0:2], 16)
        + int(raw_data[2:4], 16)
        + int(raw_data[4:6], 16)
        - 83
    ) & 0xFF
    if chk != int(raw_data[6:8], 16):
        return []
    device_code = raw_data[0:4]
    cmd_bits = bit_data[16:24]
    state = MODELS["Hamulight_AB"]["buttons"].get(cmd_bits)
    extra: dict[str, Any] = {}
    if state is None:
        state = "dim"
        extra["dim_raw"] = int(cmd_bits, 2)
    return [_make_remote_device("Hamulight_AB", device_code, state, protocol, dmsg, extra)]


def _decode_p24(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 14:
        return []
    chk = (
        97 + sum(int(raw_data[i : i + 2], 16) for i in range(0, 10, 2))
    ) & 0xFF
    if chk != int(raw_data[10:12], 16):
        return []
    cmd_bits = bit_data[32:40]
    if cmd_bits == "00000001":
        # Command 2 sent after up — ignored like in FHEM
        return []
    state = MODELS["Visivo"]["buttons"].get(cmd_bits)
    if state is None:
        return []
    return [_make_remote_device("Visivo", raw_data[2:8], state, protocol, dmsg)]


def _decode_p26(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 10:
        return []
    if int(raw_data[0:4], 16) + int(raw_data[4:8], 16) != 0xFFFF:
        return []
    if int(raw_data[8], 16) + int(raw_data[9], 16) != 0xF:
        return []
    state = MODELS["xavax"]["buttons"].get(bit_data[32:40])
    if state is None:
        return []
    return [_make_remote_device("xavax", raw_data[0:4], state, protocol, dmsg)]


def _decode_p29(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 3:
        return []
    # Fixed bits 6 and 7 must be '1'
    if bit_data[6:8] != "11":
        return []
    cmd_bits = bit_data[0:6]
    device_code = raw_data[2:3]
    dip = f"{bit_data[8:12]} ({_bits_to_switch_text(bit_data[8:12], one_is_on=False)})"
    if cmd_bits in MODELS["Buttons_five"]["buttons"]:
        model = "Buttons_five"
        state = MODELS["Buttons_five"]["buttons"][cmd_bits]
    elif cmd_bits in MODELS["Buttons_six"]["buttons"]:
        model = "Buttons_six"
        state = MODELS["Buttons_six"]["buttons"][cmd_bits]
    else:
        return []
    return [_make_remote_device(model, device_code, state, protocol, dmsg, {"dip_switches": dip})]


def _decode_p30(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 3:
        return []
    device_code = raw_data[0:2]
    state = bit_data[11]
    hc_bits = bit_data[0:8]
    hc_read = f"{hc_bits} ({_bits_to_switch_text(hc_bits, one_is_on=True)})"
    zone_bits = bit_data[8:11]
    zone_num = int(zone_bits, 2)
    zone_switches = _bits_to_switch_text(zone_bits, one_is_on=True)
    if zone_num < 6:
        zone_read = f"{zone_bits} ({zone_switches}) - Zone {zone_num + 1}"
        usersystem = "Unitec 47121"
    else:
        zone_read = f"{zone_bits} ({zone_switches}) - Zone {zone_num - 5}"
        usersystem = "Unitec 47125 or Friedland" if zone_num == 6 else "Unitec 47125"
    return [
        DecodedDevice(
            module="SD_UT",
            device_id=f"Unitec_47031_{device_code}",
            model="Unitec_47031",
            readings={
                "state": state,
                "system_housecode": hc_read,
                "zone": zone_read,
                "usersystem": usersystem,
            },
            protocol_id=protocol,
            dmsg=dmsg,
            commands={},
            event=None,
        )
    ]


def _decode_p34(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 5:
        return []
    cmd_bits = bit_data[12:20]
    state = MODELS["TR_502MSV"]["buttons"].get(cmd_bits)
    if state is None:
        return []
    return [_make_remote_device("TR_502MSV", raw_data[0:3], state, protocol, dmsg)]


def _decode_p46(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 5:
        return []
    device_code = bin_to_tristate(bit_data[0:14])
    tristate_code = bin_to_tristate(bit_data[0:18])
    if device_code is None or tristate_code is None:
        return []
    cmd_bits = bit_data[14:18]
    for model in ("Tedsen_SKX1xx", "Tedsen_SKX2xx", "Tedsen_SKX4xx", "Tedsen_SKX6xx"):
        state = MODELS[model]["buttons"].get(cmd_bits)
        if state is not None:
            return [
                _make_remote_device(
                    model,
                    device_code,
                    state,
                    protocol,
                    dmsg,
                    {"tristate_code": tristate_code},
                )
            ]
    return []


def _decode_p56(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 17:
        return []
    chk = (
        93 + sum(int(raw_data[i : i + 2], 16) for i in range(0, 14, 2))
    ) & 0xFF
    if chk != int(raw_data[14:16], 16):
        return []
    cmd_bits = bit_data[48:56]
    if cmd_bits == "00100100":
        # Command 2 sent after up or down — ignored like in FHEM
        return []
    state = MODELS["AC114_01B"]["buttons"].get(cmd_bits)
    if state is None:
        return []
    return [_make_remote_device("AC114_01B", raw_data[2:8], state, protocol, dmsg)]


def _decode_p68(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 5:
        return []
    check = (int(bit_data[9:16], 2) + int(bit_data[16:20] + "0000", 2) + 85) & 0x7F
    if check != int(bit_data[1:8], 2):
        return []
    state = MODELS["OR28V"]["buttons"].get(bit_data[10:16])
    if state is None:
        return []
    device_code = str(int(raw_data[4], 16) + 1)
    return [_make_remote_device("OR28V", device_code, state, protocol, dmsg)]


def _decode_p69(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 11:
        return []
    btn4 = bit_data[36:40]
    state = MODELS["HSM4"]["buttons"].get(btn4)
    if state is not None:
        return [_make_remote_device("HSM4", raw_data[2:9], state, protocol, dmsg)]
    return [_make_remote_device("HS1_868_BS", raw_data[2:11], "receive", protocol, dmsg)]


def _decode_p76(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) not in (15, 16):
        return []
    state = MODELS["LED_XM21_0"]["buttons"].get(bit_data[56:64])
    if state is None:
        return []
    return [_make_remote_device("LED_XM21_0", raw_data[0:14], state, protocol, dmsg)]


def _decode_p78(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 5:
        return []
    state = MODELS["BeSmart_S4"]["buttons"].get(bit_data[12:20])
    if state is None:
        return []
    return [_make_remote_device("BeSmart_S4", raw_data[0:3], state, protocol, dmsg)]


def _decode_p81(raw_data: str, _bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 3:
        return []
    return [_make_remote_device("SA_434_1_mini", raw_data, "receive", protocol, dmsg)]


def _decode_p83(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 3:
        return []
    # RH787T: bit0 == '0', bit5 == '1', bit6..11 in RH787T buttons
    if bit_data[0] == "0" and bit_data[5] == "1":
        state = MODELS["RH787T"]["buttons"].get(bit_data[6:12])
        if state is not None:
            addr_bits = bit_data[1:5]
            device_code = f"{int(addr_bits, 2):X}"
            dip = f"{addr_bits} ({_bits_to_switch_text(addr_bits, one_is_on=False)})"
            return [
                _make_remote_device(
                    "RH787T", device_code, state, protocol, dmsg, {"dip_switches": dip}
                )
            ]
    # BeEasy_TX: bit10..11 in ('01', '10')
    state = MODELS["BeEasy_TX"]["buttons"].get(bit_data[10:12])
    if state is not None:
        device_code = f"{int(bit_data[0:10] + '00', 2):03X}"
        return [_make_remote_device("BeEasy_TX", device_code, state, protocol, dmsg)]
    return []


def _decode_p86(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    hlen = len(raw_data)
    if hlen == 3:
        cmd4 = bit_data[8:12]
        device_code = raw_data[0:2]
        state = MODELS["CAME_TOP_432EV"]["buttons"].get(cmd4)
        if state is not None:
            return [_make_remote_device("CAME_TOP_432EV", device_code, state, protocol, dmsg)]
        state = MODELS["Novy_840029"]["buttons"].get(cmd4)
        if state is not None:
            return [_make_remote_device("Novy_840029", device_code, state, protocol, dmsg)]
        return []

    if hlen == 5:
        cmd10 = bit_data[8:18]
        if cmd10 in MODELS["Novy_840029"]["buttons"]:
            return [
                _make_remote_device(
                    "Novy_840029",
                    raw_data[0:2],
                    MODELS["Novy_840029"]["buttons"][cmd10],
                    protocol,
                    dmsg,
                )
            ]
        if cmd10 in MODELS["Novy_840039"]["buttons"]:
            return [
                _make_remote_device(
                    "Novy_840039",
                    raw_data[0:2],
                    MODELS["Novy_840039"]["buttons"][cmd10],
                    protocol,
                    dmsg,
                )
            ]
        cmd4 = bit_data[14:18]
        sf_code = f"{int(bit_data[0:14] + '00', 2):04X}"
        if cmd4 in MODELS["SF01_01319004"]["buttons"]:
            return [
                _make_remote_device(
                    "SF01_01319004",
                    sf_code,
                    MODELS["SF01_01319004"]["buttons"][cmd4],
                    protocol,
                    dmsg,
                )
            ]
        if cmd4 in MODELS["SF01_01319004_Typ2"]["buttons"]:
            return [
                _make_remote_device(
                    "SF01_01319004_Typ2",
                    sf_code,
                    MODELS["SF01_01319004_Typ2"]["buttons"][cmd4],
                    protocol,
                    dmsg,
                )
            ]
    return []


def _decode_p90(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 9:
        return []
    channel = MODELS["RC_10"]["channels"].get(bit_data[20:23])
    if channel is None:
        return []
    base_code = raw_data[0:4]
    device_code = f"{base_code}_{channel}"
    if channel != "all":
        state = "on" if bit_data[23] == "1" else "off"
    else:
        nibble = bit_data[20:24]
        if nibble == "0100":
            state = "on"
        elif nibble == "1000":
            state = "off"
        else:
            state = nibble
    nibble4 = bit_data[16:20]
    nibble5 = bit_data[20:24]
    nibble6to8 = bit_data[24:33]
    extra: dict[str, Any] = {"channel": channel, "x_n4": nibble4}
    if state == "on":
        extra["x_n5_8_on"] = nibble5 + nibble6to8
    elif state == "off":
        extra["x_n5_8_off"] = nibble5 + nibble6to8
    return [_make_remote_device("RC_10", device_code, state, protocol, dmsg, extra)]


def _decode_p91(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 9:
        return []
    xor_check = 0
    for ch in raw_data:
        xor_check ^= int(ch, 16)
    if xor_check != 0:
        return []

    model_nibble = raw_data[7].upper()
    model_map = {"E": "MD_210R", "4": "MD_2018R", "C": "MD_2003R"}
    model = model_map.get(model_nibble)
    if model is None:
        return []

    device_code = raw_data[0:6]
    sabotage_bit = int(bit_data[24])
    contact_bit = int(bit_data[25])
    battery_bit = int(bit_data[26])
    keepalive_bit = int(bit_data[27])

    battery = "low" if battery_bit else "ok"
    keepalive = "periodically" if keepalive_bit else "event"
    sabotage = "open" if sabotage_bit else "closed"

    readings: dict[str, Any] = {
        "battery": battery,
        "keepalive": keepalive,
        "device_type": MODELS[model]["typ"],
    }
    if model == "MD_210R":
        contact = "open" if contact_bit else "closed"
        readings["contact"] = contact
        readings["sabotage"] = sabotage
        readings["state"] = "normal" if (sabotage == "closed" and contact == "closed") else "warning"
    else:
        contact = "Alarm" if contact_bit else "no Alarm"
        readings["contact"] = contact
        readings["state"] = "normal" if contact == "no Alarm" else "warning"

    return [
        DecodedDevice(
            module="SD_UT",
            device_id=f"{model}_{device_code}",
            model=model,
            readings=readings,
            protocol_id=protocol,
            dmsg=dmsg,
            commands={},
            event=None,
        )
    ]


def _decode_p92(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 8:
        return []
    state = MODELS["Krinner_LUMIX"]["buttons"].get(bit_data[28:32])
    if state is None:
        return []
    return [_make_remote_device("Krinner_LUMIX", raw_data[0:7], state, protocol, dmsg)]


def _decode_p93(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 9:
        return []
    cmd4 = bit_data[16:20]
    inv4 = _invert_bits(bit_data[24:28])
    if cmd4 != inv4:
        return []
    state = MODELS["KL_RF01"]["buttons"].get(cmd4)
    if state is None:
        return []
    return [_make_remote_device("KL_RF01", raw_data[0:4], state, protocol, dmsg)]


def _decode_p95(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 13:
        return []
    if (int(raw_data[8:10], 16) ^ int(raw_data[10:12], 16)) != 0xFF:
        return []
    state = MODELS["Techmar"]["buttons"].get(bit_data[32:40])
    if state is None:
        return []
    return [_make_remote_device("Techmar", raw_data[0:8], state, protocol, dmsg)]


def _decode_p97(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 10:
        return []
    s = (
        int(raw_data[0:2], 16)
        + int(raw_data[2:4], 16)
        + int(raw_data[4:6], 16)
        + int(raw_data[6:8], 16)
    )
    if s != int(raw_data[8:10], 16):
        return []
    state = MODELS["Momento"]["buttons"].get(bit_data[28:32])
    if state is None:
        return []
    return [_make_remote_device("Momento", raw_data[0:7], state, protocol, dmsg)]


def _decode_p99(raw_data: str, _bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 6:
        return []
    return [_make_remote_device("Navaris", raw_data, "receive", protocol, dmsg)]


def _decode_p104(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 4:
        return []
    state = MODELS["TR60C1"]["buttons"].get(bit_data[4:16])
    if state is None:
        return []
    return [_make_remote_device("TR60C1", raw_data[0:1], state, protocol, dmsg)]


def _decode_p105(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 10:
        return []
    s = sum(int(bit_data[i : i + 8][::-1], 2) for i in range(0, 40, 8))
    if (s & 0xFF) != 1:
        return []
    if raw_data[6:8] != "83":
        return []
    state = MODELS["BF_301"]["buttons"].get(bit_data[20:24])
    if state is None:
        return []
    return [_make_remote_device("BF_301", raw_data[0:4], state, protocol, dmsg)]


def _decode_p114(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 3 or not bit_data.endswith("11111"):
        return []
    ch = MODELS["TR401"]["ch_from_bits"].get(bit_data[1:4])
    if ch is None:
        return []
    housecode = int(raw_data[1], 16) >> 1
    state = MODELS["TR401"]["buttons"][bit_data[0]]
    device_code = f"{housecode}_{ch}"
    return [
        _make_remote_device(
            "TR401", device_code, state, protocol, dmsg, {"channel": int(ch)}
        )
    ]


def _decode_p118(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) not in (6, 7):
        return []
    state = MODELS["Meikee_24"]["buttons"].get(bit_data[16:24])
    if state is None:
        return []
    return [_make_remote_device("Meikee_24", raw_data[0:4], state, protocol, dmsg)]


def _decode_p121(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 6:
        return []
    ch = MODELS["TC6861"]["ch_from_bits"].get(bit_data[16:24])
    if ch is None:
        return []
    state = MODELS["TC6861"]["buttons"].get(bit_data[0:4])
    if state is None:
        return []
    device_code = f"{raw_data[1:4]}_{ch}"
    return [
        _make_remote_device(
            "TC6861", device_code, state, protocol, dmsg, {"channel": int(ch)}
        )
    ]


def _decode_p127(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 8:
        return []
    state = MODELS["RCnoName127"]["buttons"].get(bit_data[20:28])
    if state is None:
        return []
    return [_make_remote_device("RCnoName127", raw_data[0:5], state, protocol, dmsg)]


def _decode_p128(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 6:
        return []
    state = MODELS["RCnoName128"]["buttons"].get(bit_data[16:24])
    if state is None:
        return []
    return [_make_remote_device("RCnoName128", raw_data[0:4], state, protocol, dmsg)]


def _decode_p130(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 6:
        return []
    cmd8 = bit_data[16:24]
    # Codes unique to RCnoName130 vs CREATE_6601TL / Lumention_RFSETCCT
    if cmd8 in ("11110101", "11110011"):
        model = "RCnoName130"
        state = MODELS[model]["buttons"][cmd8]
    elif cmd8 in MODELS["CREATE_6601TL"]["buttons"]:
        model = "CREATE_6601TL"
        state = MODELS[model]["buttons"][cmd8]
    else:
        return []
    return [_make_remote_device(model, raw_data[0:4], state, protocol, dmsg)]


def _decode_p132(raw_data: str, bit_data: str, protocol: str, dmsg: str) -> list[DecodedDevice]:
    if len(raw_data) != 6:
        return []
    state = MODELS["HA_HX2"]["buttons"].get(bit_data[16:24])
    if state is None:
        return []
    return [_make_remote_device("HA_HX2", raw_data[0:4], state, protocol, dmsg)]


_PROTOCOL_HANDLERS = {
    "14": _decode_p14,
    "20": _decode_p20,
    "20.1": _decode_p20,
    "22": _decode_p22,
    "24": _decode_p24,
    "26": _decode_p26,
    "29": _decode_p29,
    "30": _decode_p30,
    "34": _decode_p34,
    "46": _decode_p46,
    "56": _decode_p56,
    "68": _decode_p68,
    "69": _decode_p69,
    "76": _decode_p76,
    "78": _decode_p78,
    "81": _decode_p81,
    "83": _decode_p83,
    "86": _decode_p86,
    "90": _decode_p90,
    "91": _decode_p91,
    "91.1": _decode_p91,
    "92": _decode_p92,
    "93": _decode_p93,
    "95": _decode_p95,
    "97": _decode_p97,
    "99": _decode_p99,
    "104": _decode_p104,
    "105": _decode_p105,
    "114": _decode_p114,
    "118": _decode_p118,
    "121": _decode_p121,
    "127": _decode_p127,
    "128": _decode_p128,
    "130": _decode_p130,
    "132": _decode_p132,
}


@register("SD_UT")
def decode(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Decode an ``SD_UT`` dmsg (``P<id>#<hex>``)."""
    match = _DMSG_RE.match(dmsg)
    if match is None:
        return []
    protocol, raw_data = match.group(1), match.group(2).upper()
    handler = _PROTOCOL_HANDLERS.get(protocol)
    if handler is None:
        return []
    try:
        bit_data = hex_str_to_bin_str(raw_data)
        return handler(raw_data, bit_data, protocol, dmsg)
    except (ValueError, IndexError, KeyError):
        return []
