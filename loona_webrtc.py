"""Compatibility entry point for loona_webrtc."""

from pathlib import Path
import sys

from loona_robot.standalone import webrtc as _implementation

if __name__ == "__main__":
    raise SystemExit(_implementation.main(default_config=Path(__file__).resolve().with_name("loona.local.toml")))

sys.modules[__name__] = _implementation
