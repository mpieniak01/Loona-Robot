"""Compatibility entry point for loona_setup."""

import sys

from loona_robot import setup as _implementation

sys.modules[__name__] = _implementation
