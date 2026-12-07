"""Compatibility entry point for loona_usb_receiver."""

import sys

from loona_robot.standalone import usb as _implementation

if __name__ == "__main__":
    raise SystemExit(_implementation.main())

sys.modules[__name__] = _implementation
