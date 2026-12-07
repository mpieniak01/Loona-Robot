"""Compatibility entry point for loona_protocol."""

import sys

from loona_robot import protocol as _implementation

sys.modules[__name__] = _implementation
