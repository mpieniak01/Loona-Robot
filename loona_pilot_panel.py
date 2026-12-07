"""Compatibility entry point for loona_pilot_panel."""

import sys

from loona_robot import controller as _implementation

sys.modules[__name__] = _implementation
