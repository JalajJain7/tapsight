"""tapsight: let a coding agent see and tap a real device screen."""

from .device import Device, Frame, TapsightError, find_port

__version__ = "0.1.0.dev0"
__all__ = ["Device", "Frame", "TapsightError", "find_port", "__version__"]
