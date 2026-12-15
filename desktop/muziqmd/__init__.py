"""MuZiqMD — a local music player (PySide6 desktop app for Linux and Windows)."""
APP_NAME = "MuZiqMD"
AUTHOR = "CodME"
try:
    from ._version import VERSION
except ImportError:  # running from a source checkout
    VERSION = "2.6.1"
