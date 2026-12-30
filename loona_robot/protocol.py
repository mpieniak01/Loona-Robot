"""Wire framing and command numbers observed in Loona's local control session."""

from dataclasses import dataclass
import struct


COMM_CONNECT_INIT = 1
COMM_HEARTBEAT = 2
COMM_BATTERY = 3
COMM_CURRENT_MODE = 4
COMM_ASK_VERSION = 8
POSTURE = 404
GAME_DANCE = 100000
PROGRAM_GAME_MODE = 101200
SYSTEM_SETTING = 100600
SYSTEM_SETTING_BRIGHTNESS = 2
SYSTEM_SETTING_GET_INFO = 4
SYSTEM_SETTING_RECHARGE = 9
SYSTEM_SETTING_PRIVACY = 21
CONTROL_DRIVE_MODEL = 100900
CONTROL_DRIVE_JOIN = 1
CONTROL_DRIVE_WHEELS = 100

_HEADER = struct.Struct("<II")
_SIZE = struct.Struct("<I")
MAX_FRAME = 256 * 1024


@dataclass(frozen=True)
class Frame:
    command: int
    body: bytes


def int32(value):
    return struct.pack("<i", value)


def ints32(*values):
    return struct.pack(f"<{len(values)}i", *values)


def encode_frame(command, body=b""):
    length = _SIZE.size + len(body)
    if length > MAX_FRAME:
        raise ValueError("Loona frame is too large.")
    return _HEADER.pack(length, command) + body


class FrameDecoder:
    """Keep only the incomplete tail between socket reads."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, chunk):
        self._buffer.extend(chunk)
        frames = []
        cursor = 0
        while len(self._buffer) - cursor >= _SIZE.size:
            length = _SIZE.unpack_from(self._buffer, cursor)[0]
            if not _SIZE.size <= length <= MAX_FRAME:
                raise ValueError("Invalid Loona frame size.")
            end = cursor + _SIZE.size + length
            if end > len(self._buffer):
                break
            command = _SIZE.unpack_from(self._buffer, cursor + _SIZE.size)[0]
            frames.append(Frame(command, bytes(self._buffer[cursor + _HEADER.size:end])))
            cursor = end
        del self._buffer[:cursor]
        return frames
