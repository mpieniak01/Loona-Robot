"""Compatibility entry point for loona_keyi."""

import sys

from loona_robot import keyi as _implementation

sys.modules[__name__] = _implementation
