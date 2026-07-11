#!/usr/bin/env bash
# install.sh — NOVA OS One-Command Installer
# This is the main entry point for installing NOVA OS. It orchestrates the
# execution of all installation scripts in the correct order.
#
# Usage:
#   ./install.sh              # Run all install steps
#   ./install.sh --step base  # Run only the base step
#   ./install.sh --step nvidia  # Run only the NVIDIA step
#   ./install.sh --skip nvidia  # Skip the NVIDIA step (e.g., for CPU-only)
#
# Steps (in order):
#   1. base      — Ubuntu base packages
#   2. nvidia    — NVIDIA driver + CUDA (skipped if --skip nvidia)
#   3. ollama    — Ollama + AI models
#   4. hyprland  — Wayland + Hyprland compositor
#   5. nova      — NOVA services + systemd enable

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="/tmp/nova-install.log"

# Step control
STEP=""
SKIP_NVIDIA=false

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

# ─── Argument Parsing ─────────────────────────────────────────────────────────

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --step)
                STEP="${2:-}"
                shift 2
                ;;
            --skip)
                if [[ "${2:-}" == "nvidia" ]]; then
                    SKIP_NVIDIA=true
                fi
                shift 2
                ;;
            --help|-h)
                show_help
                exit 0
                ;;
            *)
                error "Unknown argument: $1"
                show_help
                exit 1
                ;;
        esac
    done
}

show_help() {
    cat << 'EOF'
NOVA OS Installer — One-Command Installation

Usage:
  ./install.sh [options]

Options:
  --step <name>     Run only a specific step (base, nvidia, ollama, hyprland, nova)
  --skip nvidia     Skip NVIDIA driver installation (CPU-only mode)
  --help, -h        Show this help message

Steps:
  1. base      — Ubuntu base packages (build tools, Python, audio, GTK4)
  2. nvidia    — NVIDIA driver + CUDA toolkit (requires reboot)
  3. ollama    — Ollama AI runtime + model downloads (~80 GB)
  4. hyprland  — Wayland compositor + display manager
  5. nova      — NOVA services + systemd enable

Examples:
  ./install.sh              # Full install
  ./install.sh --step base  # Install only base packages
  ./install.sh --skip nvidia # Full install without NVIDIA
EOF
}

# ─── Step Runners ─────────────────────────────────────────────────────────────

run_step() {
    local step="$1"
    local script="$SCRIPT_DIR/scripts/${step}.sh"

    if [[ ! -f "$script" ]]; then
        fail "Script not found: $script"
    fi

    log ""
    log "═══════════════════════════════════════════════════════"
    log "  Running step: $step"
    log "  Script: $script"
    log "═══════════════════════════════════════════════════════"
    log ""

    chmod +x "$script"
    "$script" || fail "Step '$step' failed. Check logs above."
}

run_all_steps() {
    log ""
    log "Starting full NOVA OS installation..."
    log "This will take 1-4 hours depending on your system and connection."
    log ""

    # Step 1: Base
    run_step "install-base"

    # Step 2: NVIDIA (optional, requires reboot)
    if [[ "$SKIP_NVIDIA" == false ]]; then
        run_step "install-nvidia"
        log ""
        log "═══════════════════════════════════════════════════════"
        log "  REBOOT REQUIRED before continuing."
        log "═══════════════════════════════════════════════════════"
        log ""
        read -rp "Reboot now? [y/N] " confirm
        if [[ "$confirm" =~ ^[Yy]$ ]]; then
            sudo reboot
        else
            log "Please reboot manually, then run:  ./install.sh"
            exit 0
        fi
    else
        log "Skipping NVIDIA installation (CPU-only mode)."
    fi

    # Step 3: Ollama
    run_step "install-ollama"

    # Step 4: Hyprland
    run_step "install-hyprland"

    # Step 5: NOVA services
    run_step "setup-nova"
}

run_single_step() {
    case "$STEP" in
        base)
            run_step "install-base"
            ;;
        nvidia)
            run_step "install-nvidia"
            ;;
        ollama)
            run_step "install-ollama"
            ;;
        hyprland)
            run_step "install-hyprland"
            ;;
        nova)
            run_step "setup-nova"
            ;;
        *)
            error "Unknown step: $STEP"
            show_help
            exit 1
            ;;
    esac
}

# ─── Banner ───────────────────────────────────────────────────────────────────

print_banner() {
    cat << 'EOF'

╔══════════════════════════════════════════════════════════════╗
║                                                              ║
║   ██╗   ██╗ ██████╗  █████╗     ███████╗ ██████╗            ║
║   ██║   ██║██╔═══██╗██╔══██╗    ██╔════╝██╔═══██╗           ║
║   ██║   ██║██║   ██║███████║    ███████╗██║   ██║           ║
║   ╚██╗ ██╔╝██║   ██║██╔══██║    ╚════██║██║   ██║           ║
║    ╚████╔╝ ╚██████╔╝██║  ██║    ███████║╚██████╔╝           ║
║     ╚═══╝   ╚═════╝ ╚═╝  ╚═╝    ╚══════╝ ╚═════╝            ║
║                                                              ║
║          AI-Native Operating System Installer                ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝

EOF
}

# ─── Main ─────────────────────────────────────────────────────────────────────

main() {
    print_banner
    parse_args "$@"

    log "NOVA OS Installer started at $(date)"
    log "Log file: $LOG_FILE"
    log "Script directory: $SCRIPT_DIR"
    log ""

    if [[ -n "$STEP" ]]; then
        run_single_step
    else
        run_all_steps
    fi

    log ""
    log "╔══════════════════════════════════════════════════════════════╗"
    log "║   ✓ NOVA OS Installation Complete!                           ║"
    log "╚══════════════════════════════════════════════════════════════╝"
    log ""
    log "Quick start commands:"
    log "  sudo systemctl start nova-core nova-voice nova-screen nova-exec"
    log "  nova-status"
    log "  nova-logs nova-core"
    log ""
    log "Reboot to launch Hyprland via greetd."
    log ""
}

main "$@"
