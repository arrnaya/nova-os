"""NOVA Shell — GTK4/Adwaita UI Layer for NOVA OS."""

from .main import NOVAApp, main
from .command_palette import CommandPalette
from .ambient_sidebar import AmbientSidebar
from .activity_feed import ActivityFeed
from .workspace_manager import WorkspaceManager

__version__ = "0.1.0"
__all__ = [
    "NOVAApp",
    "main",
    "CommandPalette",
    "AmbientSidebar",
    "ActivityFeed",
    "WorkspaceManager",
]
