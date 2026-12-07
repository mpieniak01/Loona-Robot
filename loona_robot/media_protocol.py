"""Wire format for WebRTC signaling over Loona's existing LAN session."""

import json
import struct


CMD = 100900
SUB_SESSION = 3
SUB_SIGNALING = 5
SUB_REMOTE_START = 6
ST_START = 0
ST_ACCEPTED = 1
ST_STOP = 2
ST_STOPPED = 3
ST_READY = 5
ACT_SDP_OFFER = "SDP_OFFER"
ACT_SDP_ANSWER = "SDP_ANSWER"
ACT_ICE_CANDIDATE = "ICE_CANDIDATE"

_SUBCOMMAND = struct.Struct("<i")
_JSON_SUBCOMMANDS = {SUB_SESSION, SUB_SIGNALING}
_SDP_LINE_END = r"\r\n"


def json_message(fields):
    return json.dumps(fields, separators=(",", ":"))


def encode_message(subcommand, fields):
    return _SUBCOMMAND.pack(subcommand) + json_message(fields).encode("utf-8")


def decode_message(payload):
    if len(payload) < _SUBCOMMAND.size:
        return None, {}
    subcommand, = _SUBCOMMAND.unpack_from(payload)
    if subcommand not in _JSON_SUBCOMMANDS:
        return subcommand, {}
    try:
        fields = json.loads(payload[_SUBCOMMAND.size:])
    except (ValueError, RecursionError):
        return subcommand, {}
    return subcommand, fields if isinstance(fields, dict) else {}


def encode_offer(sdp):
    # JSON escapes line endings on the wire and the robot decodes them once.
    return json_message({"type": "offer", "sdp": sdp})


def decode_sdp(sdp):
    return sdp.replace(_SDP_LINE_END, "\r\n")
