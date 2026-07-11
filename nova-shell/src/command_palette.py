"""NOVA Command Palette — floating overlay for intent input."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gdk
import httpx
import threading
import json
from pathlib import Path
from typing import Optional, Callable


class CommandPalette(Adw.ApplicationWindow):
    """Main NOVA command palette — a floating frosted-glass overlay.

    The palette appears centered on screen when the user presses Super+Space
    or says "Hey Nova". It supports four states:
        LISTENING   — empty, showing suggestion chips
        THINKING    — user submitted, NOVA is processing
        RESPONSE    — NOVA replied, showing actions
        CONFIRMATION — dangerous action requiring explicit confirmation
    """

    _CORE_URL = "http://localhost:8765/intent"
    _CSS_PATH = Path(__file__).parent / "assets" / "nova.css"

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app)
        self.set_title("NOVA Command Palette")
        self.set_default_size(680, 120)
        self.set_decorated(False)
        self.add_css_class("nova-palette")

        # Center on screen
        self.set_modal(False)
        self.set_resizable(False)

        # Load CSS if not already loaded by main app
        self._apply_css()

        # Main vertical box
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_content(vbox)

        # ── Input row ──
        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        input_row.add_css_class("nova-input-row")
        vbox.append(input_row)

        # Status dot (pulse indicator)
        self.status_dot = Gtk.Label(label="●")
        self.status_dot.add_css_class("nova-dot")
        input_row.append(self.status_dot)

        # Text entry
        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.set_placeholder_text("Ask NOVA anything...")
        self.entry.add_css_class("nova-entry")
        self.entry.connect("activate", self._on_submit)
        input_row.append(self.entry)

        # Mic button (visual only for now)
        self.mic_button = Gtk.Button(label="🎤")
        self.mic_button.add_css_class("nova-button-ghost")
        self.mic_button.set_tooltip_text("Voice input (hold Super+V)")
        input_row.append(self.mic_button)

        # ── Suggestions row (LISTENING state) ──
        self.suggestions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.suggestions_box.add_css_class("nova-results")
        self.suggestions_box.set_visible(True)
        vbox.append(self.suggestions_box)

        for suggestion in [
            "Draft reply to Sarah's email",
            "Open Q3 report",
            "Set focus mode for 2 hours",
        ]:
            chip = Gtk.Button(label=suggestion)
            chip.add_css_class("nova-suggestion-chip")
            chip.connect("clicked", self._on_chip_clicked, suggestion)
            self.suggestions_box.append(chip)

        # ── Thinking state ──
        self.thinking_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.thinking_box.add_css_class("nova-results")
        self.thinking_box.set_visible(False)
        vbox.append(self.thinking_box)

        self.thinking_label = Gtk.Label(label="Analyzing context...")
        self.thinking_label.add_css_class("nova-mono")
        self.thinking_label.set_xalign(0)
        self.thinking_box.append(self.thinking_label)

        self.model_label = Gtk.Label(label="Llama 3.3 70B · local")
        self.model_label.add_css_class("nova-label-muted")
        self.model_label.set_xalign(0)
        self.thinking_box.append(self.model_label)

        # ── Results area ──
        self.results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.results_box.add_css_class("nova-results")
        self.results_box.set_visible(False)
        vbox.append(self.results_box)

        # ── Confirmation area ──
        self.confirmation_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.confirmation_box.add_css_class("nova-confirmation")
        self.confirmation_box.set_visible(False)
        vbox.append(self.confirmation_box)

        # Keyboard shortcuts
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_press)
        self.add_controller(key_ctrl)

        self._pending_confirmation: Optional[dict] = None
        self._on_hide_callback: Optional[Callable[[], None]] = None

    def _apply_css(self) -> None:
        """Load the NOVA CSS theme if not already loaded globally."""
        if self._CSS_PATH.exists():
            css = Gtk.CssProvider()
            css.load_from_path(str(self._CSS_PATH))
            display = Gdk.Display.get_default()
            if display:
                Gtk.StyleContext.add_provider_for_display(
                    display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )

    # ── State management ──

    def _set_state(self, state: str) -> None:
        """Transition the palette to one of the four states."""
        self.suggestions_box.set_visible(state == "LISTENING")
        self.thinking_box.set_visible(state == "THINKING")
        self.results_box.set_visible(state == "RESPONSE")
        self.confirmation_box.set_visible(state == "CONFIRMATION")

        if state == "THINKING":
            self.status_dot.add_css_class("nova-dot-thinking")
        else:
            self.status_dot.remove_css_class("nova-dot-thinking")

        # Resize to content
        if state in ("LISTENING", "THINKING"):
            self.set_default_size(680, -1)
        elif state == "CONFIRMATION":
            self.set_default_size(680, 260)

    def _clear_results(self) -> None:
        """Remove all children from the results box."""
        child = self.results_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.results_box.remove(child)
            child = next_child

    def _clear_confirmation(self) -> None:
        """Remove all children from the confirmation box."""
        child = self.confirmation_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.confirmation_box.remove(child)
            child = next_child

    # ── Event handlers ──

    def _on_key_press(
        self, _ctrl: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType
    ) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.hide()
            if self._on_hide_callback:
                self._on_hide_callback()
            return True
        return False

    def _on_chip_clicked(self, _button: Gtk.Button, suggestion: str) -> None:
        self.entry.set_text(suggestion)
        self._on_submit(self.entry)

    def _on_submit(self, entry: Gtk.Entry) -> None:
        text = entry.get_text().strip()
        if not text:
            return
        entry.set_text("")
        self._set_state("THINKING")
        self.thinking_label.set_label("Analyzing context...")

        # Send intent to nova-core in a background thread
        thread = threading.Thread(target=self._send_intent, args=(text,), daemon=True)
        thread.start()

    def _send_intent(self, text: str) -> None:
        """POST intent to nova-core and marshal result back to GTK thread."""
        try:
            with httpx.Client(timeout=60.0) as client:
                response = client.post(
                    self._CORE_URL,
                    json={"text": text, "source": "shell", "context_override": {}},
                )
                response.raise_for_status()
                result = response.json()
                GLib.idle_add(self._show_result, result)
        except Exception as exc:
            GLib.idle_add(self._show_error, str(exc))

    def _show_result(self, result: dict) -> None:
        """Display the intent response in the palette."""
        needs_confirmation = result.get("needs_confirmation", False)

        if needs_confirmation:
            self._show_confirmation(result)
            return

        self._set_state("RESPONSE")
        self._clear_results()

        # Response text
        response_text = result.get("response", "")
        if response_text:
            response_label = Gtk.Label(label=response_text)
            response_label.set_wrap(True)
            response_label.set_xalign(0)
            response_label.add_css_class("nova-response")
            self.results_box.append(response_label)

        # Actions taken
        for action in result.get("actions", [])[:3]:
            desc = action.get("description", "")
            success = action.get("success", True)
            icon = "✓" if success else "✗"
            action_label = Gtk.Label(label=f"{icon} {desc}")
            action_label.add_css_class("nova-action")
            action_label.set_xalign(0)
            if not success:
                action_label.add_css_class("nova-dot-danger")
            self.results_box.append(action_label)

        # Voice response hint (if any)
        voice_response = result.get("voice_response")
        if voice_response and voice_response != response_text:
            voice_label = Gtk.Label(label=f"🎤 {voice_response}")
            voice_label.add_css_class("nova-label-muted")
            voice_label.set_xalign(0)
            self.results_box.append(voice_label)

        self.set_default_size(680, -1)

    def _show_confirmation(self, result: dict) -> None:
        """Display a confirmation prompt for dangerous actions."""
        self._set_state("CONFIRMATION")
        self._clear_confirmation()
        self._pending_confirmation = result

        msg = result.get("confirmation_message", "This action requires confirmation.")
        confirm_label = Gtk.Label(label=msg)
        confirm_label.set_wrap(True)
        confirm_label.set_xalign(0)
        confirm_label.add_css_class("nova-response")
        self.confirmation_box.append(confirm_label)

        button_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        button_row.set_halign(Gtk.Align.END)
        button_row.set_margin_top(8)
        self.confirmation_box.append(button_row)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.add_css_class("nova-button-ghost")
        cancel_btn.connect("clicked", self._on_confirmation_cancel)
        button_row.append(cancel_btn)

        confirm_btn = Gtk.Button(label="Yes, proceed")
        confirm_btn.add_css_class("nova-button-danger")
        confirm_btn.connect("clicked", self._on_confirmation_confirm)
        button_row.append(confirm_btn)

    def _on_confirmation_cancel(self, _btn: Gtk.Button) -> None:
        self._pending_confirmation = None
        self._clear_results()
        self._set_state("LISTENING")

    def _on_confirmation_confirm(self, _btn: Gtk.Button) -> None:
        if self._pending_confirmation:
            # For a real implementation, this would send a confirmation
            # back to nova-core. Here we just show the result.
            self._show_result({
                "response": "Action confirmed and executed.",
                "actions": self._pending_confirmation.get("actions", []),
                "needs_confirmation": False,
            })
        self._pending_confirmation = None

    def _show_error(self, message: str) -> None:
        """Display an error message in the palette."""
        self._set_state("RESPONSE")
        self._clear_results()

        error_label = Gtk.Label(label=f"Error: {message}")
        error_label.set_wrap(True)
        error_label.set_xalign(0)
        error_label.add_css_class("nova-dot-danger")
        self.results_box.append(error_label)
        self.set_default_size(680, -1)

    # ── Public API ──

    def present_palette(self) -> None:
        """Show and raise the palette, resetting it to the LISTENING state."""
        self._set_state("LISTENING")
        self._clear_results()
        self._clear_confirmation()
        self.entry.set_text("")
        self.present()
        self.entry.grab_focus()

    def set_on_hide(self, callback: Callable[[], None]) -> None:
        """Register a callback invoked when the palette is hidden."""
        self._on_hide_callback = callback

    def update_thinking_status(self, text: str, model: str = "") -> None:
        """Update the thinking label and model indicator (for external use)."""
        self.thinking_label.set_label(text)
        if model:
            self.model_label.set_label(model)
