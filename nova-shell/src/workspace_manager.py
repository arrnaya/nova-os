"""NOVA Workspace Manager — workspace indicator and system status bar."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib
import threading
import httpx
from typing import Optional, Callable, List


class WorkspaceManager(Gtk.Box):
    """Bottom bar widget showing workspace dots, NOVA input, and system stats.

    Layout (left to right):
        - Workspace dots (4-6 workspaces, active highlighted)
        - Center: NOVA command input pill
        - Right: System stats (CPU%, GPU temp, time) in mono
    """

    _CORE_HEALTH_URL = "http://localhost:8765/health"
    _REFRESH_MS = 2000

    def __init__(self, on_submit: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.add_css_class("nova-workspace-bar")
        self.set_hexpand(True)

        self._on_submit = on_submit
        self._active_workspace = 0
        self._workspace_count = 4

        # ── Left: Workspace dots ──
        self.dots_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.dots_box.set_margin_start(8)
        self.append(self.dots_box)

        self._workspace_dots: List[Gtk.Label] = []
        self._render_dots()

        # ── Center: NOVA command input ──
        self.input_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.input_box.set_hexpand(True)
        self.input_box.set_halign(Gtk.Align.CENTER)
        self.append(self.input_box)

        self.command_entry = Gtk.Entry()
        self.command_entry.set_placeholder_text("Ask NOVA anything...")
        self.command_entry.add_css_class("nova-bottom-input")
        self.command_entry.set_size_request(400, -1)
        self.command_entry.connect("activate", self._on_entry_activate)
        self.input_box.append(self.command_entry)

        # Mic icon button
        self.mic_btn = Gtk.Button(label="🎤")
        self.mic_btn.add_css_class("nova-button-ghost")
        self.mic_btn.set_margin_start(8)
        self.mic_btn.set_tooltip_text("Voice input")
        self.input_box.append(self.mic_btn)

        # ── Right: System stats ──
        self.stats_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.stats_box.set_margin_end(16)
        self.stats_box.set_halign(Gtk.Align.END)
        self.append(self.stats_box)

        self.cpu_label = Gtk.Label(label="CPU —")
        self.cpu_label.add_css_class("nova-status-text")
        self.stats_box.append(self.cpu_label)

        self.gpu_label = Gtk.Label(label="GPU —")
        self.gpu_label.add_css_class("nova-status-text")
        self.stats_box.append(self.gpu_label)

        self.time_label = Gtk.Label(label="--:--")
        self.time_label.add_css_class("nova-status-text")
        self.stats_box.append(self.time_label)

        # Start background timers
        self._clock_timeout: Optional[int] = None
        self._stats_timeout: Optional[int] = None
        self._start_timers()

    # ── Dots rendering ──

    def _render_dots(self) -> None:
        """Rebuild the workspace dot indicators."""
        child = self.dots_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.dots_box.remove(child)
            child = next_child
        self._workspace_dots.clear()

        for i in range(self._workspace_count):
            dot = Gtk.Label(label="●")
            dot.add_css_class("nova-workspace-dot")
            if i == self._active_workspace:
                dot.add_css_class("nova-workspace-dot-active")
            dot.set_size_request(20 if i == self._active_workspace else 8, 8)
            self.dots_box.append(dot)
            self._workspace_dots.append(dot)

    def set_active_workspace(self, index: int) -> None:
        """Highlight the given workspace index."""
        if 0 <= index < self._workspace_count:
            self._active_workspace = index
            self._render_dots()

    def set_workspace_count(self, count: int) -> None:
        """Change the number of displayed workspace dots."""
        self._workspace_count = max(1, min(count, 10))
        self._render_dots()

    # ── Entry ──

    def _on_entry_activate(self, entry: Gtk.Entry) -> None:
        text = entry.get_text().strip()
        if text and self._on_submit:
            self._on_submit(text)
        entry.set_text("")

    def focus_input(self) -> None:
        """Grab focus on the command entry."""
        self.command_entry.grab_focus()

    # ── Background timers ──

    def _start_timers(self) -> None:
        self._clock_timeout = GLib.timeout_add(1000, self._tick_clock)
        self._stats_timeout = GLib.timeout_add(self._REFRESH_MS, self._tick_stats)

    def _tick_clock(self) -> bool:
        from datetime import datetime

        self.time_label.set_label(datetime.now().strftime("%H:%M"))
        return True

    def _tick_stats(self) -> bool:
        """Fetch system stats in a background thread."""
        thread = threading.Thread(target=self._fetch_stats, daemon=True)
        thread.start()
        return True

    def _fetch_stats(self) -> None:
        """Read CPU/GPU stats and nova-core health in background."""
        cpu = self._read_cpu()
        gpu = self._read_gpu_temp()
        core_ok = self._check_core()

        GLib.idle_add(self._update_stats, cpu, gpu, core_ok)

    def _read_cpu(self) -> str:
        """Read CPU usage percentage."""
        try:
            import psutil

            return f"CPU {psutil.cpu_percent(interval=0.1):.0f}%"
        except Exception:
            return "CPU —"

    def _read_gpu_temp(self) -> str:
        """Read GPU temperature via nvidia-smi."""
        try:
            import subprocess

            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode == 0:
                temp = result.stdout.strip()
                return f"GPU {temp}°C"
        except Exception:
            pass
        return "GPU —"

    def _check_core(self) -> bool:
        """Quick health check against nova-core."""
        try:
            with httpx.Client(timeout=2.0) as client:
                r = client.get(self._CORE_HEALTH_URL)
                return r.status_code == 200 and r.json().get("status") == "ok"
        except Exception:
            return False

    def _update_stats(self, cpu: str, gpu: str, core_ok: bool) -> None:
        self.cpu_label.set_label(cpu)
        self.gpu_label.set_label(gpu)

        if not core_ok:
            self.cpu_label.set_markup(
                f'<span foreground="#E24B4A">{cpu}</span>'
            )

    # ── Public API ──

    def stop(self) -> None:
        """Stop background timers."""
        if self._clock_timeout is not None:
            GLib.source_remove(self._clock_timeout)
            self._clock_timeout = None
        if self._stats_timeout is not None:
            GLib.source_remove(self._stats_timeout)
            self._stats_timeout = None

    def set_mic_callback(self, callback: Callable[[], None]) -> None:
        """Set the callback for the mic button."""
        self.mic_btn.connect("clicked", lambda _b: callback())
