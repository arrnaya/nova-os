"""NOVA Activity Feed — scrollable list of recent NOVA actions."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib
from datetime import datetime
from typing import List, Dict, Optional


class ActivityFeed(Gtk.Box):
    """Scrollable activity feed showing recent NOVA actions with timestamps.

    Each item displays:
        - Timestamp (mono, muted)
        - Action description
        - Optional detail line (mono, muted)
        - Reversibility indicator / undo link
    """

    MAX_ITEMS = 50

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("nova-card")
        self.set_vexpand(True)

        # Title
        title = Gtk.Label(label="RECENT ACTIONS")
        title.add_css_class("nova-sidebar-section-title")
        title.set_xalign(0)
        title.set_margin_bottom(8)
        self.append(title)

        # Scrollable list
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_min_content_height(200)
        self.append(scroll)

        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        scroll.set_child(self.list_box)

        # Internal store
        self._items: List[Dict] = []

    def add_item(
        self,
        action: str,
        detail: str = "",
        reversible: bool = False,
        timestamp: Optional[datetime] = None,
        on_undo: Optional[callable] = None,
    ) -> None:
        """Append a new activity item to the feed."""
        ts = timestamp or datetime.now()
        item = {
            "action": action,
            "detail": detail,
            "reversible": reversible,
            "timestamp": ts,
            "on_undo": on_undo,
        }
        self._items.insert(0, item)
        self._items = self._items[: self.MAX_ITEMS]

        # Build UI row
        row = self._build_row(item)
        first = self.list_box.get_first_child()
        if first:
            self.list_box.insert_child_after(row, first)
        else:
            self.list_box.append(row)

        # Prune excess widgets if needed
        while len(self._items) > self.MAX_ITEMS:
            last = self.list_box.get_last_child()
            if last:
                self.list_box.remove(last)

    def _build_row(self, item: Dict) -> Gtk.Box:
        """Build a GTK row widget for an activity item."""
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        row.add_css_class("nova-activity-item")

        # Top line: timestamp + action
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.append(top)

        ts_str = item["timestamp"].strftime("%H:%M:%S")
        ts_label = Gtk.Label(label=ts_str)
        ts_label.add_css_class("nova-activity-timestamp")
        ts_label.set_size_request(60, -1)
        ts_label.set_xalign(0)
        top.append(ts_label)

        action_label = Gtk.Label(label=item["action"])
        action_label.add_css_class("nova-activity-action")
        action_label.set_hexpand(True)
        action_label.set_xalign(0)
        action_label.set_wrap(True)
        top.append(action_label)

        # Reversibility indicator
        if item["reversible"]:
            undo_btn = Gtk.Button(label="Undo")
            undo_btn.add_css_class("nova-button-ghost")
            undo_btn.set_size_request(50, -1)
            if item["on_undo"]:
                undo_btn.connect("clicked", lambda _b: item["on_undo"]())
            top.append(undo_btn)
        else:
            irreversible = Gtk.Label(label="—")
            irreversible.add_css_class("nova-label-muted")
            top.append(irreversible)

        # Detail line (if any)
        if item["detail"]:
            detail_label = Gtk.Label(label=item["detail"])
            detail_label.add_css_class("nova-activity-detail")
            detail_label.set_xalign(0)
            detail_label.set_margin_start(68)
            row.append(detail_label)

        return row

    def clear(self) -> None:
        """Remove all items from the feed."""
        self._items.clear()
        child = self.list_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.list_box.remove(child)
            child = next_child

    def load_mock_data(self) -> None:
        """Populate with realistic mock data for demo/development."""
        mock = [
            (
                "Opened Q3_Financial_2025.pdf",
                "PDF viewer · 2.4 MB",
                True,
            ),
            (
                "Searched for design team emails",
                "3 matches in inbox",
                False,
            ),
            (
                "Created summary paragraph",
                "312 words · Saved to Drafts",
                True,
            ),
            (
                "Waiting: confirm email send",
                "5 recipients · Subject: Q3 Review",
                True,
            ),
            (
                "Set system volume to 40%",
                "PipeWire · Master channel",
                True,
            ),
            (
                "Opened nova_core/planner.py",
                "VS Code · Line 142",
                False,
            ),
            (
                "Executed Python snippet",
                "print(sorted(files)) · 0.02s",
                False,
            ),
        ]
        for action, detail, rev in mock:
            self.add_item(action, detail, reversible=rev)

    def get_items(self) -> List[Dict]:
        """Return a shallow copy of the internal items list."""
        return list(self._items)
