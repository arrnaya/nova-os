"""NOVA Shell — GTK4/Adwaita application entry point.

This module defines the main NOVA application that ties together:
    - CommandPalette (floating overlay, Super+Space)
    - AmbientSidebar (persistent 320px panel, Super+N)
    - ActivityFeed (embedded in sidebar or standalone window)
    - WorkspaceManager (bottom bar with workspace dots + input)

All components connect to nova-core at http://localhost:8765.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gdk
from pathlib import Path
import sys

from .command_palette import CommandPalette
from .ambient_sidebar import AmbientSidebar
from .activity_feed import ActivityFeed
from .workspace_manager import WorkspaceManager


# ── CSS Theme ──
_CSS_PATH = Path(__file__).parent / "assets" / "nova.css"


def _load_nova_css() -> None:
    """Load the global NOVA CSS theme into the default display."""
    if not _CSS_PATH.exists():
        print(f"[NOVA Shell] Warning: CSS not found at {_CSS_PATH}", file=sys.stderr)
        return

    css = Gtk.CssProvider()
    css.load_from_path(str(_CSS_PATH))
    display = Gdk.Display.get_default()
    if display:
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


class NOVAApp(Adw.Application):
    """Main NOVA Shell application.

    Keyboard shortcuts:
        Super+Space   — Show command palette
        Super+N       — Toggle ambient sidebar
        Super+Shift+S — Screenshot + ask NOVA
        Super+V       — Voice input trigger
        Escape        — Hide active overlay
    """

    def __init__(self) -> None:
        super().__init__(
            application_id="com.arrnaya.nova.shell",
            flags=0,
        )
        self._palette: CommandPalette | None = None
        self._sidebar: AmbientSidebar | None = None
        self._main_window: Adw.ApplicationWindow | None = None

    def do_activate(self) -> None:
        """Called when the application is activated."""
        _load_nova_css()

        # ── Create main desktop window ──
        if not self._main_window:
            self._main_window = self._build_main_window()

        self._main_window.present()

        # ── Create overlays ──
        if not self._palette:
            self._palette = CommandPalette(self)
            self._palette.set_on_hide(self._on_palette_hide)

        if not self._sidebar:
            self._sidebar = AmbientSidebar(self)

        # Show sidebar by default
        self._sidebar.present_sidebar()

        # Setup global keyboard shortcuts
        self._setup_shortcuts()

    def _build_main_window(self) -> Adw.ApplicationWindow:
        """Build the main desktop window with workspace manager and activity feed."""
        win = Adw.ApplicationWindow(application=self)
        win.set_title("NOVA Desktop")
        win.set_default_size(1280, 800)

        # Main layout: sidebar (if docked) + content area + bottom bar
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        win.set_content(main_box)

        # Content area (center)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.set_hexpand(True)
        content.set_vexpand(True)
        main_box.append(content)

        # Placeholder desktop label
        desktop_label = Gtk.Label(label="NOVA OS Desktop")
        desktop_label.add_css_class("nova-display")
        desktop_label.set_vexpand(True)
        desktop_label.set_markup(
            '<span foreground="#6B6960" size="x-large">NOVA OS</span>\n'
            '<span foreground="#3A3A35" size="small">Press Super+Space to summon NOVA</span>'
        )
        content.append(desktop_label)

        # Activity feed (embedded in main window, right side or bottom)
        self._activity_feed = ActivityFeed()
        self._activity_feed.set_visible(False)  # Hidden by default; can be toggled
        self._activity_feed.load_mock_data()
        content.append(self._activity_feed)

        # Bottom bar with workspace manager
        self._workspace_manager = WorkspaceManager(on_submit=self._on_bottom_bar_submit)
        self._workspace_manager.set_mic_callback(self._on_voice_trigger)
        main_box.append(self._workspace_manager)

        return win

    # ── Keyboard shortcuts ──

    def _setup_shortcuts(self) -> None:
        """Register global keyboard shortcuts."""
        shortcut_ctrl = Gtk.ShortcutController()
        shortcut_ctrl.set_scope(Gtk.ShortcutScope.APPLICATION)

        # Super+Space → Command palette
        palette_trigger = Gtk.KeyvalTrigger.new(Gdk.KEY_space, Gdk.ModifierType.SUPER_MASK)
        palette_action = Gtk.CallbackAction.new(self._shortcut_palette)
        shortcut_ctrl.add_shortcut(Gtk.Shortcut.new(palette_trigger, palette_action))

        # Super+N → Toggle sidebar
        sidebar_trigger = Gtk.KeyvalTrigger.new(Gdk.KEY_n, Gdk.ModifierType.SUPER_MASK)
        sidebar_action = Gtk.CallbackAction.new(self._shortcut_sidebar)
        shortcut_ctrl.add_shortcut(Gtk.Shortcut.new(sidebar_trigger, sidebar_action))

        # Super+Shift+S → Screenshot ask
        screenshot_trigger = Gtk.KeyvalTrigger.new(
            Gdk.KEY_s, Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.SHIFT_MASK
        )
        screenshot_action = Gtk.CallbackAction.new(self._shortcut_screenshot)
        shortcut_ctrl.add_shortcut(Gtk.Shortcut.new(screenshot_trigger, screenshot_action))

        # Super+V → Voice trigger
        voice_trigger = Gtk.KeyvalTrigger.new(Gdk.KEY_v, Gdk.ModifierType.SUPER_MASK)
        voice_action = Gtk.CallbackAction.new(self._shortcut_voice)
        shortcut_ctrl.add_shortcut(Gtk.Shortcut.new(voice_trigger, voice_action))

        self.add_controller(shortcut_ctrl)

    def _shortcut_palette(
        self, _controller: Gtk.ShortcutController, _shortcut: Gtk.Shortcut
    ) -> bool:
        if self._palette:
            self._palette.present_palette()
        return True

    def _shortcut_sidebar(
        self, _controller: Gtk.ShortcutController, _shortcut: Gtk.Shortcut
    ) -> bool:
        if self._sidebar:
            self._sidebar.toggle_visibility()
        return True

    def _shortcut_screenshot(
        self, _controller: Gtk.ShortcutController, _shortcut: Gtk.Shortcut
    ) -> bool:
        # In a real implementation, this would capture the screen and
        # send it to nova-core with an "ask about this" prompt.
        if self._palette:
            self._palette.present_palette()
            self._palette.entry.set_text("What do you see on my screen?")
            self._palette.entry.activate()
        return True

    def _shortcut_voice(
        self, _controller: Gtk.ShortcutController, _shortcut: Gtk.Shortcut
    ) -> bool:
        self._on_voice_trigger()
        return True

    # ── Event handlers ──

    def _on_bottom_bar_submit(self, text: str) -> None:
        """Handle text submitted from the bottom-bar command entry."""
        if self._palette:
            self._palette.present_palette()
            self._palette.entry.set_text(text)
            self._palette.entry.activate()

    def _on_palette_hide(self) -> None:
        """Called when the command palette is hidden."""
        # Return focus to the workspace manager input
        if hasattr(self, "_workspace_manager"):
            self._workspace_manager.focus_input()

    def _on_voice_trigger(self) -> None:
        """Handle voice input trigger (Super+V or mic button)."""
        # In a real implementation, this would signal nova-voice or
        # activate a voice overlay. For now, we focus the palette.
        if self._palette:
            self._palette.present_palette()
            self._palette.entry.set_placeholder_text("Listening... (speak now)")

    # ── Public API for external components ──

    def show_palette(self) -> None:
        """Show the command palette programmatically."""
        if self._palette:
            self._palette.present_palette()

    def show_sidebar(self) -> None:
        """Show the ambient sidebar programmatically."""
        if self._sidebar:
            self._sidebar.present_sidebar()

    def hide_sidebar(self) -> None:
        """Hide the ambient sidebar programmatically."""
        if self._sidebar:
            self._sidebar.hide()

    def toggle_activity_feed(self) -> None:
        """Toggle the visibility of the embedded activity feed."""
        if hasattr(self, "_activity_feed"):
            visible = self._activity_feed.is_visible()
            self._activity_feed.set_visible(not visible)

    def add_activity(self, action: str, detail: str = "", reversible: bool = False) -> None:
        """Add an entry to the activity feed."""
        if hasattr(self, "_activity_feed"):
            self._activity_feed.add_item(action, detail, reversible)

    def update_sidebar_task(self, title: str, steps: list, active_step: int = 0) -> None:
        """Update the active task display in the sidebar."""
        if self._sidebar:
            self._sidebar.set_active_task(title, steps, active_step)

    def do_shutdown(self) -> None:
        """Clean up on application shutdown."""
        if hasattr(self, "_workspace_manager"):
            self._workspace_manager.stop()
        if self._sidebar:
            self._sidebar.close_sidebar()
        super().do_shutdown()


# ── Entry point ──

def main() -> int:
    """Run the NOVA Shell application."""
    app = NOVAApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
