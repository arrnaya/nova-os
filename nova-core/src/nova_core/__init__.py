"""NOVA OS Intelligence Core Service.

The intelligence core is the central brain of NOVA OS. It receives user intents
(voice, text, or shell), plans multi-step tasks using LangGraph, routes to the
appropriate AI model, and coordinates execution across file, browser, app, email,
code, and search agents.
"""

__version__ = "0.1.0"

from .config import settings

__all__ = ["settings", "__version__"]
