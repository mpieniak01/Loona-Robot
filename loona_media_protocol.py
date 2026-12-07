"""Compatibility entry point for loona_media_protocol."""

import sys

from loona_robot import media_protocol as _implementation

sys.modules[__name__] = _implementation
