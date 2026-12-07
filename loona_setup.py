"""Local account profile and pilot configuration."""

from functools import partial
import json


def load_profile(path):
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return profile if valid_profile(profile) else None


def valid_profile(profile):
    return (isinstance(profile, dict) and set(profile) == {"user_id", "host", "guide"}
            and type(profile["user_id"]) is int and profile["user_id"] > 0
            and isinstance(profile["host"], str) and bool(profile["host"])
            and type(profile["guide"]) is int)


def native_pilot(config_file, config, host, pin):
    from loona_native_lan import Reader
    from loona_pilot_panel import Pilot
    from loona_status import configured_profile, configured_tls, prepare_connection

    tls = configured_tls(config_file, config)
    profile = configured_profile(config_file.resolve(), config)
    prepare_connection(host, pin, profile, **tls)
    return Pilot(host, profile=profile, reader_factory=partial(Reader, fingerprint=pin, tls=tls))
