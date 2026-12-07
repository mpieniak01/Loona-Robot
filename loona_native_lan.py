"""Compatibility entry point for loona_native_lan."""

import sys

from loona_robot import transport as _implementation

sys.modules[__name__] = _implementation
