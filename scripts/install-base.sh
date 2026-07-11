#!/usr/bin/env bash
# install-base.sh — Ubuntu Base Package Installation for NOVA OS
# Installs essential build tools, Python, audio, UI libraries, and utilities
# that all other NOVA components depend on.

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
NOVA_USER="${USER}"
LOG_FILE="/tmp/nova-install-base.log"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

error() {
    echo "[ERROR] $*" | tee -a "$LOG_FILE" >&2
}

fail() {
    error "$*"
    exit 1
}

# ─── Prerequisites ───────────────────────────────────────────────────────────

check_os() {
    log "Checking OS compatibility..."
    if ! grep -q "Ubuntu 24.04" /etc/os-release 2>/dev/null; then
        log "WARNING: NOVA OS is designed for Ubuntu 24.04 LTS. Continuing anyway."
    fi
}

check_root() {
    if [[ "$EUID" -eq 0 ]]; then
        fail "Do not run this script as root. Run as a regular user with sudo privileges."
    fi
}

check_sudo() {
    if ! sudo -n true 2>/dev/null; then
        log "Sudo privileges required. You may be prompted for your password."
        sudo -v || fail "Sudo access is required."
    fi
}

# ─── APT Update & Upgrade ─────────────────────────────────────────────────────

update_system() {
    log "Updating package lists..."
    sudo apt update -y || fail "apt update failed"

    log "Upgrading installed packages..."
    sudo apt upgrade -y || fail "apt upgrade failed"
}

# ─── Essential Build Tools ──────────────────────────────────────────────────────

install_build_tools() {
    log "Installing build tools and compilers..."
    sudo apt install -y \
        build-essential \
        git \
        curl \
        wget \
        cmake \
        pkg-config \
        libssl-dev \
        libffi-dev \
        libgl1-mesa-dev \
        libglu1-mesa-dev \
        || fail "Build tools installation failed"
}

# ─── Python 3.12 Environment ──────────────────────────────────────────────────

install_python() {
    log "Installing Python 3.12 and tooling..."
    sudo apt install -y \
        python3.12 \
        python3.12-venv \
        python3.12-dev \
        python3-pip \
        || fail "Python installation failed"

    # Install uv for fast Python package management
    if ! command -v uv &>/dev/null; then
        log "Installing uv (Python package manager)..."
        curl -LsSf https://astral.sh/uv/install.sh | sh
        # Ensure uv is on PATH for current session
        export PATH="$HOME/.local/bin:$PATH"
    fi

    # Install pipx for isolated tool installs
    if ! command -v pipx &>/dev/null; then
        log "Installing pipx..."
        sudo apt install -y pipx
        pipx ensurepath
    fi
}

# ─── Audio Stack (PipeWire) ───────────────────────────────────────────────────

install_audio() {
    log "Installing PipeWire audio stack..."
    sudo apt install -y \
        pipewire \
        pipewire-alsa \
        pipewire-pulse \
        pipewire-jack \
        wireplumber \
        pavucontrol \
        alsa-utils \
        portaudio19-dev \
        || fail "Audio stack installation failed"

    # Enable user services
    log "Enabling PipeWire user services..."
    systemctl --user enable --now pipewire.service 2>/dev/null || true
    systemctl --user enable --now pipewire-pulse.service 2>/dev/null || true
    systemctl --user enable --now wireplumber.service 2>/dev/null || true

    # List devices for user reference
    log "Audio devices detected:"
    arecord -l 2>/dev/null || log "  (No recording devices found yet)"
    aplay -l 2>/dev/null || log "  (No playback devices found yet)"
}

# ─── GTK4 / Adwaita UI Libraries ──────────────────────────────────────────────

install_ui_libs() {
    log "Installing GTK4 and Adwaita libraries..."
    sudo apt install -y \
        libgtk-4-dev \
        libadwaita-1-dev \
        libgtk-4-bin \
        || fail "GTK4/Adwaita installation failed"
}

# ─── Accessibility & Desktop Tools ────────────────────────────────────────────

install_desktop_tools() {
    log "Installing accessibility and desktop tools..."
    sudo apt install -y \
        xdotool \
        at-spi2-core \
        scrot \
        grim \
        slurp \
        wl-clipboard \
        jq \
        unzip \
        sqlite3 \
        || fail "Desktop tools installation failed"
}

# ─── Fonts ────────────────────────────────────────────────────────────────────

install_fonts() {
    log "Installing fonts..."
    sudo apt install -y \
        fonts-inter \
        fonts-jetbrains-mono \
        || true  # Non-critical; may not be in default repos

    # Install Geist font if available via npm or manual
    if ! fc-list | grep -qi "geist"; then
        log "Geist font not found. You can install it manually from:"
        log "  https://github.com/vercel/geist-font"
    fi
}

# ─── Verification ───────────────────────────────────────────────────────────────

verify_installation() {
    log "Verifying installation..."

    local failed=0

    command -v python3.12 &>/dev/null || { error "python3.12 not found"; failed=1; }
    command -v git &>/dev/null || { error "git not found"; failed=1; }
    command -v cmake &>/dev/null || { error "cmake not found"; failed=1; }
    command -v curl &>/dev/null || { error "curl not found"; failed=1; }
    command -v jq &>/dev/null || { error "jq not found"; failed=1; }
    command -v sqlite3 &>/dev/null || { error "sqlite3 not found"; failed=1; }

    if [[ "$failed" -eq 1 ]]; then
        fail "Verification failed. Check the log at $LOG_FILE"
    fi

    log "All base packages verified successfully."
}

# ─── Main ─────────────────────────────────────────────────────────────────────

main() {
    log "╔══════════════════════════════════════════════════╗"
    log "║   NOVA OS — Base Package Installation            ║"
    log "╚══════════════════════════════════════════════════╝"
    log ""
    log "This script installs the foundational packages required by NOVA OS."
    log "Log file: $LOG_FILE"
    log ""

    check_os
    check_root
    check_sudo

    update_system
    install_build_tools
    install_python
    install_audio
    install_ui_libs
    install_desktop_tools
    install_fonts
    verify_installation

    log ""
    log "✓ Base packages installed successfully."
    log ""
    log "Next steps:"
    log "  1. Run scripts/install-nvidia.sh  (if you have an NVIDIA GPU)"
    log "  2. Run scripts/install-ollama.sh  (for AI models)"
    log "  3. Run scripts/install-hyprland.sh (for the Wayland compositor)"
    log ""
}

main "$@"
