"""Allowlisted system information and privacy switches used by Hello Loona."""

import json

from loona_robot import protocol

PRIVACY_SWITCHES = ("camera", "microphone", "voice_interaction", "ai_draw")
BOOLEAN_SETTINGS = PRIVACY_SWITCHES + (
    "ai_chat", "image_text", "image_text_chat", "auto_gpt", "listen_actively",
    "face_recognition", "is_auto_drive_out", "is_hello_auto_drive_out",
    "is_auto_recharge", "is_no_inter_auto_recharge",
)
SCALAR_SETTINGS = (
    "recharge_battery", "recharge_minutes", "recharge_priority",
    "auto_exit_charge_max_battery", "hello_exit_charge_max_battery",
    "not_disturb_start_time", "not_disturb_end_time",
)


RECHARGE_SWITCHES = ("is_auto_recharge", "is_no_inter_auto_recharge", "is_auto_drive_out", "is_hello_auto_drive_out")
RECHARGE_LIMITS = {
    "recharge_battery": (20, 45), "recharge_minutes": (30, 90), "recharge_priority": (0, 1),
    "auto_exit_charge_max_battery": (70, 100), "hello_exit_charge_max_battery": (50, 100),
    "not_disturb_start_time": (0, 86400), "not_disturb_end_time": (0, 86400),
}
RECHARGE_KEYS = (*RECHARGE_SWITCHES, *RECHARGE_LIMITS)


def recharge_settings(current, patch):
    if not patch or not set(patch) <= set(RECHARGE_KEYS):
        raise ValueError("Niepoprawne ustawienia ładowania.")
    if not all(key in current for key in RECHARGE_KEYS):
        raise ValueError("Loona nie zwróciła pełnych ustawień ładowania.")
    result = {}
    for key in RECHARGE_KEYS:
        value = patch.get(key, current[key])
        if key in RECHARGE_SWITCHES:
            if type(value) is not bool:
                raise ValueError(f"Niepoprawny przełącznik: {key}.")
        else:
            if key not in patch and isinstance(value, str) and value.isdecimal():
                value = int(value)
            minimum, maximum = RECHARGE_LIMITS[key]
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"Niepoprawna wartość: {key} ({minimum}–{maximum}).")
        result[key] = value
    return result


def recharge_matches(actual, expected):
    if actual is None:
        return False
    try:
        return all(int(actual[key]) == int(value) for key, value in expected.items())
    except (KeyError, ValueError, TypeError):
        return False


def system_settings_values(frame):
    """Return a fresh allowlisted snapshot, or None for an unrelated/invalid frame."""
    marker = protocol.int32(protocol.SYSTEM_SETTING_GET_INFO)
    if frame.command != protocol.SYSTEM_SETTING or not frame.body.startswith(marker):
        return None
    try:
        values = json.loads(frame.body[len(marker):])
    except (ValueError, RecursionError):
        return None
    if not isinstance(values, dict):
        return None
    result = {}
    for key in BOOLEAN_SETTINGS:
        value = values.get(key)
        if type(value) is bool or type(value) is int and value in (0, 1):
            result[key] = bool(value)
        elif isinstance(value, str) and value in ("0", "1"):
            result[key] = value == "1"
    for key in SCALAR_SETTINGS:
        value = values.get(key)
        if type(value) is int and 0 <= value <= 86400:
            result[key] = value
        elif isinstance(value, str) and 0 < len(value) <= 24:
            result[key] = value
    voice = values.get("voice")
    if type(voice) is int or isinstance(voice, str) and 0 < len(voice) <= 80:
        result["voice"] = voice
    paths = values.get("recharge_failed_twice_paths")
    if isinstance(paths, list):
        result["recharge_failed_twice_paths"] = len(paths)
    return result
