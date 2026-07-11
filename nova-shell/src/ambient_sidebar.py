"""NOVA Ambient Sidebar — persistent 320px context panel."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gdk
import httpx
import threading
from datetime import datetime
from typing import List, Dict, Optional


class AmbientSidebar(Adw.ApplicationWindow):
    """Persistent 320px ambient sidebar showing NOVA's current awareness.

    Sections:
        1. NOVA Header — logo + status
        2. Current Context — what NOVA sees on screen
        3. Active Task — multi-step progress (if any)
        4. Recent Actions — scrollable feed of recent actions
        5. Memory Fragments — relevant context from memory
        6. Proactive Suggestion — bottom suggestion card
    """

    _CORE_CONTEXT_URL = "http://localhost:8765/context"
    _CORE_HEALTH_URL = "http://localhost:8765/health"
    _REFRESH_MS = 5000

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app)
        self.set_title("NOVA Sidebar")
        self.set_default_size(320, 900)
        self.set_decorated(False)
        self.add_css_class("nova-sidebar")

        # Pin to left edge, full height
        self.set_resizable(False)

        # Main scrollable container
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.set_content(scroll)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        vbox.set_vexpand(True)
        scroll.set_child(vbox)

        # ── 1. NOVA Header ──
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.add_css_class("nova-sidebar-header")
        vbox.append(header)

        # Logo mark (using a label as a geometric approximation)
        logo = Gtk.Label(label="N")
        logo.add_css_class("nova-display")
        logo.set_markup(
            '<span foreground="#7F77DD" font_weight="bold" size="x-large">N</span>'
        )
        header.append(logo)

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_box.set_hexpand(True)
        header.append(title_box)

        title = Gtk.Label(label="NOVA")
        title.add_css_class("nova-display")
        title.set_xalign(0)
        title_box.append(title)

        self.status_label = Gtk.Label(label="● Listening · Local")
        self.status_label.add_css_class("nova-label-muted")
        self.status_label.set_xalign(0)
        title_box.append(self.status_label)

        # ── 2. Current Context Card ──
        context_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        context_section.add_css_class("nova-sidebar-section")
        vbox.append(context_section)

        context_title = Gtk.Label(label="WHAT NOVA SEES")
        context_title.add_css_class("nova-sidebar-section-title")
        context_title.set_xalign(0)
        context_section.append(context_title)

        self.context_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.context_card.add_css_class("nova-context-card")
        context_section.append(self.context_card)

        self.context_text = Gtk.Label(label="Screen context loading...")
        self.context_text.set_wrap(True)
        self.context_text.set_xalign(0)
        self.context_text.add_css_class("nova-label-muted")
        self.context_card.append(self.context_text)

        self.context_timestamp = Gtk.Label(label="Updated —")
        self.context_timestamp.set_xalign(0)
        self.context_timestamp.add_css_class("nova-label-muted")
        self.context_card.append(self.context_timestamp)

        # ── 3. Active Task ──
        self.task_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.task_section.add_css_class("nova-sidebar-section")
        self.task_section.set_visible(False)
        vbox.append(self.task_section)

        task_title = Gtk.Label(label="IN PROGRESS")
        task_title.add_css_class("nova-sidebar-section-title")
        task_title.set_xalign(0)
        self.task_section.append(task_title)

        self.task_label = Gtk.Label(label="")
        self.task_label.set_xalign(0)
        self.task_label.add_css_class("nova-display")
        self.task_section.append(self.task_label)

        self.task_steps = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.task_section.append(self.task_steps)

        self.task_elapsed = Gtk.Label(label="")
        self.task_elapsed.set_xalign(0)
        self.task_elapsed.add_css_class("nova-label-muted")
        self.task_section.append(self.task_elapsed)

        # ── 4. Recent Actions Feed ──
        actions_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        actions_section.add_css_class("nova-sidebar-section")
        vbox.append(actions_section)

        actions_title = Gtk.Label(label="RECENT ACTIONS")
        actions_title.add_css_class("nova-sidebar-section-title")
        actions_title.set_xalign(0)
        actions_section.append(actions_title)

        self.actions_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        actions_section.append(self.actions_list)

        # ── 5. Memory Fragments ──
        memory_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        memory_section.add_css_class("nova-sidebar-section")
        vbox.append(memory_section)

        memory_title = Gtk.Label(label="CONTEXT FROM MEMORY")
        memory_title.add_css_class("nova-sidebar-section-title")
        memory_title.set_xalign(0)
        memory_section.append(memory_title)

        self.memory_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        memory_section.append(self.memory_box)

        # ── 6. Proactive Suggestion ──
        self.suggestion_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.suggestion_box.add_css_class("nova-suggestion-bottom")
        self.suggestion_box.set_margin_bottom(16)
        vbox.append(self.suggestion_box)

        suggest_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.suggestion_box.append(suggest_header)

        suggest_icon = Gtk.Label(label="✦")
        suggest_icon.set_markup('<span foreground="#7F77DD">✦</span>')
        suggest_header.append(suggest_icon)

        suggest_title = Gtk.Label(label="NOVA suggests")
        suggest_title.add_css_class("nova-label-muted")
        suggest_title.set_xalign(0)
        suggest_header.append(suggest_title)

        self.suggestion_text = Gtk.Label(
            label="Your 2pm meeting is in 28 minutes. Want me to prepare a briefing?"
        )
        self.suggestion_text.set_wrap(True)
        self.suggestion_text.set_xalign(0)
        self.suggestion_text.set_margin_top(4)
        self.suggestion_box.append(self.suggestion_text)

        suggest_buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        suggest_buttons.set_margin_top(8)
        suggest_buttons.set_halign(Gtk.Align.START)
        self.suggestion_box.append(suggest_buttons)

        yes_btn = Gtk.Button(label="Yes, prepare")
        yes_btn.add_css_class("nova-button-ghost")
        yes_btn.connect("clicked", self._on_suggestion_yes)
        suggest_buttons.append(yes_btn)

        no_btn = Gtk.Button(label="Not now")
        no_btn.add_css_class("nova-button-ghost")
        no_btn.connect("clicked", self._on_suggestion_no)
        suggest_buttons.append(no_btn)

        # Keyboard shortcuts
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_press)
        self.add_controller(key_ctrl)

        # Start background refresh
        self._refresh_timeout: Optional[int] = None
        self._start_refresh()

    # ── Event handlers ──

    def _on_key_press(
        self, _ctrl: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType
    ) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _on_suggestion_yes(self, _btn: Gtk.Button) -> None:
        self.suggestion_text.set_label("Preparing briefing...")
        # In a real implementation, this would send an intent to nova-core

    def _on_suggestion_no(self, _btn: Gtk.Button) -> None:
        self.suggestion_box.set_visible(False)

    # ── Data refresh ──

    def _start_refresh(self) -> None:
        """Begin periodic background refresh from nova-core."""
        self._refresh_timeout = GLib.timeout_add(self._REFRESH_MS, self._tick_refresh)

    def _tick_refresh(self) -> bool:
        """GLib timeout callback — fires every _REFRESH_MS."""
        thread = threading.Thread(target=self._fetch_context, daemon=True)
        thread.start()
        return True  # Continue timeout

    def _fetch_context(self) -> None:
        """Fetch context from nova-core and marshal to GTK thread."""
        try:
            with httpx.Client(timeout=5.0) as client:
                ctx_resp = client.get(self._CORE_CONTEXT_URL)
                ctx_resp.raise_for_status()
                context = ctx_resp.json()

                health_resp = client.get(self._CORE_HEALTH_URL)
                health = health_resp.json() if health_resp.status_code == 200 else {}

                GLib.idle_add(self._update_ui, context, health)
        except Exception:
            # Silently fail — sidebar shows stale data until core comes back
            pass

    def _update_ui(self, context: dict, health: dict) -> None:
        """Update all sidebar widgets from fetched context."""
        # Context card
        screen = context.get("screen", "No screen context available")
        self.context_text.set_label(screen[:200])
        self.context_timestamp.set_label(
            f"Updated {datetime.now().strftime('%H:%M:%S')}"
        )

        # Status
        models_loaded = health.get("models_loaded", False)
        status = "● Online · Local" if models_loaded else "● Offline"
        self.status_label.set_label(status)

        # Recent actions (mock if empty)
        recent_files = context.get("recent_files", [])
        self._update_actions(recent_files)

        # Memory (mock)
        self._update_memory([
            {
                "title": "Design team review",
                "body": "Last meeting: Mon. Participants: Sarah, Raj, Mike. Action items: 3 pending.",
            },
            {
                "title": "Q3 Report",
                "body": "You've opened this 4 times this week. Last edit: Tuesday.",
            },
        ])

    def _update_actions(self, recent_files: List[Dict]) -> None:
        """Repopulate the recent actions list."""
        child = self.actions_list.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.actions_list.remove(child)
            child = next_child

        # If no real data, show mock actions
        if not recent_files:
            actions = [
                ("Opened Q3_Financial_2025.pdf", "2m ago", "done"),
                ("Searched for design team emails", "4m ago", "in-progress"),
                ("Created summary paragraph", "4m ago", "done"),
                ("Waiting: confirm email send", "4m ago", "pending"),
                ("Set system volume to 40%", "12m ago", "done"),
            ]
        else:
            actions = [
                (f"Opened {f.get('name', 'file')}", "recent", "done")
                for f in recent_files[:5]
            ]

        for desc, time_str, status in actions:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("nova-action-item")

            if status == "done":
                row.add_css_class("nova-action-item-done")
            elif status == "pending":
                row.add_css_class("nova-action-item-pending")
            else:
                row.add_css_class("nova-action-item-in-progress")

            desc_label = Gtk.Label(label=desc)
            desc_label.set_hexpand(True)
            desc_label.set_xalign(0)
            desc_label.add_css_class("nova-label-muted")
            row.append(desc_label)

            time_label = Gtk.Label(label=time_str)
            time_label.set_xalign(1)
            time_label.add_css_class("nova-label-muted")
            row.append(time_label)

            self.actions_list.append(row)

    def _update_memory(self, memories: List[Dict]) -> None:
        """Repopulate the memory fragments section."""
        child = self.memory_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.memory_box.remove(child)
            child = next_child

        for mem in memories:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.add_css_class("nova-memory-card")

            title = Gtk.Label(label=mem.get("title", ""))
            title.set_xalign(0)
            title.add_css_class("nova-display")
            card.append(title)

            body = Gtk.Label(label=mem.get("body", ""))
            body.set_wrap(True)
            body.set_xalign(0)
            body.add_css_class("nova-label-muted")
            card.append(body)

            self.memory_box.append(card)

    def set_active_task(self, title: str, steps: List[str], active_step: int = 0) -> None:
        """Show or update the active task progress section."""
        if not title:
            self.task_section.set_visible(False)
            return

        self.task_section.set_visible(True)
        self.task_label.set_label(title)

        child = self.task_steps.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.task_steps.remove(child)
            child = next_child

        for i, step in enumerate(steps):
            step_label = Gtk.Label(label=f"Step {i+1}: {step}")
            step_label.set_xalign(0)
            step_label.add_css_class("nova-progress-step")

            if i < active_step:
                step_label.add_css_class("nova-progress-step-done")
            elif i == active_step:
                step_label.add_css_class("nova-progress-step-active")

            self.task_steps.append(step_label)

        self.task_elapsed.set_label(f"{active_step + 1} / {len(steps)} steps")

    # ── Public API ──

    def present_sidebar(self) -> None:
        """Show the sidebar."""
        self.present()

    def toggle_visibility(self) -> None:
        """Toggle between visible and hidden."""
        if self.is_visible():
            self.hide()
        else:
            self.present_sidebar()

    def close_sidebar(self) -> None:
        """Hide the sidebar and stop background refresh."""
        if self._refresh_timeout is not None:
            GLib.source_remove(self._refresh_timeout)
            self._refresh_timeout = None
        self.hide()
