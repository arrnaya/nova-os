"""NOVA Screen Perception Service.

Captures screen content, analyzes it via LLaVA vision model,
and sends context updates to the NOVA Intelligence Core.
"""

from .capture import ScreenCapture
from .vision import VisionAnalyzer
from .main import ScreenDaemon

__version__ = "0.1.0"

__all__ = [
    "ScreenCapture",
    "VisionAnalyzer",
    "ScreenDaemon",
]
