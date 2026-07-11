#!/usr/bin/env bash
# install-hyprland.sh — Wayland + Hyprland Compositor Setup for NOVA OS
# Installs Hyprland, Waybar, Rofi, and other Wayland ecosystem tools.
# Also configures the display manager (greetd) to launch Hyprland on login.

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
LOG_FILE="/tmp/nova-install-hyprland.log"
NOVA_USER="${USER}"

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

# ─── Prerequisites ────────────────────────────────────────────────────────────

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

# ─── Install Hyprland & Wayland Tools ─────────────────────────────────────────

install_hyprland() {
    log "Adding Hyprland development repository..."

    # Add Hyprland PPA
    if ! grep -q "hyprland-development-community" /etc/apt/sources.list.d/*.list 2>/dev/null; then
        sudo add-apt-repository -y ppa:hyprland-development-community/hyprland-git || \
            fail "Failed to add Hyprland PPA"
        sudo apt update -y || fail "apt update failed after adding PPA"
    else
        log "Hyprland PPA already present."
    fi

    log "Installing Hyprland and related packages..."
    sudo apt install -y \
        hyprland \
        hyprpaper \
        hyprlock \
        hypridle \
        waybar \
        rofi-wayland \
        wl-clipboard \
        grim \
        slurp \
        foot \
        || fail "Hyprland installation failed"
}

# ─── Display Manager (greetd) ──────────────────────────────────────────────────

install_display_manager() {
    log "Installing greetd (display manager)..."
    sudo apt install -y greetd || fail "greetd installation failed"

    log "Configuring greetd to launch Hyprland..."

    sudo mkdir -p /etc/greetd
    sudo tee /etc/greetd/config.toml << EOF
[terminal]
vt = 1

[default_session]
command = "Hyprland"
user = "${NOVA_USER}"
EOF

    sudo systemctl enable greetd || fail "Failed to enable greetd"
}

# ─── Additional Wayland Utilities ────────────────────────────────────────────

install_wayland_utils() {
    log "Installing additional Wayland utilities..."
    sudo apt install -y \
        mako-notifier \
        libnotify-bin \
        xdg-desktop-portal \
        xdg-desktop-portal-wlr \
        xdg-utils \
        || true  # Some may not be available in all repos; non-critical
}

# ─── Configuration Directories ────────────────────────────────────────────────

setup_config_dirs() {
    log "Creating Hyprland configuration directories..."
    mkdir -p ~/.config/hypr
    mkdir -p ~/.config/waybar
    mkdir -p ~/.config/rofi

    log "Config directories created:"
    log "  ~/.config/hypr"
    log "  ~/.config/waybar"
    log "  ~/.config/rofi"
}

# ─── Verification ─────────────────────────────────────────────────────────────

verify_installation() {
    log "Verifying Hyprland installation..."

    if command -v Hyprland &>/dev/null; then
        log "  ✓ Hyprland found: $(which Hyprland)"
    else
        error "  ✗ Hyprland not found in PATH"
    fi

    if command -v waybar &>/dev/null; then
        log "  ✓ Waybar found"
    else
        error "  ✗ Waybar not found"
    fi

    if command -v rofi &>/dev/null; then
        log "  ✓ Rofi found"
    else
        error "  ✗ Rofi not found"
    fi

    if systemctl is-enabled greetd &>/dev/null; then
        log "  ✓ greetd enabled"
    else
        error "  ✗ greetd not enabled"
    fi
}

# ─── Main ─────────────────────────────────────────────────────────────────────

main() {
    log "╔══════════════════════════════════════════════════╗"
    log "║   NOVA OS — Hyprland + Wayland Setup              ║"
    log "╚══════════════════════════════════════════════════╝"
    log ""
    log "This script installs the Hyprland Wayland compositor and related tools."
    log "Log file: $LOG_FILE"
    log ""

    check_root
    check_sudo

    install_hyprland
    install_display_manager
    install_wayland_utils
    setup_config_dirs
    verify_installation

    log ""
    log "✓ Hyprland and Wayland setup complete."
    log ""
    log "Next steps:"
    log "  1. Copy config/hyprland.conf to ~/.config/hypr/ (or run setup-nova.sh)"
    log "  2. Reboot to start Hyprland via greetd"
    log "  3. Run scripts/setup-nova.sh to install NOVA services"
    log ""
}

main "$@"
