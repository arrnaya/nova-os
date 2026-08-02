#!/usr/bin/env bash
# setup-nova.sh — NOVA Services Setup and systemd Enable
# Installs NOVA Python services into a virtual environment, copies config files,
# installs systemd units, and enables all services to start on boot.

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
LOG_FILE="/tmp/nova-setup.log"
NOVA_HOME="/opt/nova"
NOVA_USER="${USER}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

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

check_prerequisites() {
    log "Checking prerequisites..."

    if ! command -v python3.12 &>/dev/null; then
        fail "python3.12 is required. Run scripts/install-base.sh first."
    fi

    if ! command -v ollama &>/dev/null; then
        error "Ollama not found. Run scripts/install-ollama.sh first (recommended)."
        read -rp "Continue anyway? [y/N] " confirm
        [[ "$confirm" =~ ^[Yy]$ ]] || exit 0
    fi
}

# ─── Create NOVA Home ─────────────────────────────────────────────────────────

setup_nova_home() {
    log "Setting up NOVA home directory: $NOVA_HOME"
    sudo mkdir -p "$NOVA_HOME"
    sudo chown "$NOVA_USER:$NOVA_USER" "$NOVA_HOME"

    # Create subdirectories
    mkdir -p "$NOVA_HOME/logs"
    mkdir -p "$NOVA_HOME/src"

    log "NOVA home directory ready."
}

# ─── Virtual Environment ────────────────────────────────────────────────────

setup_venv() {
    log "Creating Python virtual environment at $NOVA_HOME/venv..."

    if [[ -d "$NOVA_HOME/venv" ]]; then
        log "Virtual environment already exists. Reusing."
    else
        python3.12 -m venv "$NOVA_HOME/venv" || fail "Failed to create virtual environment"
        log "Virtual environment created."
    fi

    # Upgrade pip
    "$NOVA_HOME/venv/bin/pip" install --upgrade pip setuptools wheel | tee -a "$LOG_FILE"
}

# ─── Install NOVA Packages ────────────────────────────────────────────────────

install_nova_packages() {
    log "Installing NOVA service packages..."
    log "Project root: $PROJECT_ROOT"

    local services=(
        "nova-core"
        "nova-voice"
        "nova-exec"
        "nova-shell"
        "nova-utility"
        "nova-performance"
    )

    for service in "${services[@]}"; do
        local service_path="$PROJECT_ROOT/$service"
        if [[ -f "$service_path/pyproject.toml" ]]; then
            log "Installing $service..."
            "$NOVA_HOME/venv/bin/pip" install -e "$service_path[all]" | tee -a "$LOG_FILE" || \
                error "Failed to install $service. Check dependencies in pyproject.toml."
        else
            error "pyproject.toml not found for $service — skipping"
        fi
    done
}

# ─── Configuration Files ───────────────────────────────────────────────────────

setup_configs() {
    log "Copying NOVA configuration files..."

    mkdir -p ~/.nova
    mkdir -p ~/.config/hypr
    mkdir -p ~/.config/systemd/user

    # Main config
    if [[ -f "$PROJECT_ROOT/config/nova.toml" ]]; then
        cp "$PROJECT_ROOT/config/nova.toml" ~/.nova/nova.toml
        log "  Copied nova.toml → ~/.nova/nova.toml"
    else
        error "  config/nova.toml not found — skipping"
    fi

    # Hyprland config
    if [[ -f "$PROJECT_ROOT/config/hyprland.conf" ]]; then
        cp "$PROJECT_ROOT/config/hyprland.conf" ~/.config/hypr/hyprland.conf
        log "  Copied hyprland.conf → ~/.config/hypr/hyprland.conf"
    else
        error "  config/hyprland.conf not found — skipping"
    fi
}

# ─── systemd Services ─────────────────────────────────────────────────────────

install_systemd_services() {
    log "Installing systemd service units..."

    local services=(
        "nova-core"
        "nova-voice"
        "nova-screen"
        "nova-exec"
        "nova-utility"
        "nova-performance"
        "nova-upgrade"
    )

    for service in "${services[@]}"; do
        local unit_file="$PROJECT_ROOT/config/systemd/${service}.service"
        if [[ -f "$unit_file" ]]; then
            sudo cp "$unit_file" /etc/systemd/system/
            # Replace %i with actual user if present
            sudo sed -i "s/%i/$NOVA_USER/g" "/etc/systemd/system/${service}.service" 2>/dev/null || true
            log "  Installed ${service}.service"
        else
            error "  ${service}.service not found — skipping"
        fi
    done

    sudo systemctl daemon-reload
}

enable_services() {
    log "Enabling NOVA services to start on boot..."

    local services=(
        "nova-core"
        "nova-voice"
        "nova-screen"
        "nova-exec"
        "nova-utility"
        "nova-performance"
        "nova-upgrade"
    )

    for service in "${services[@]}"; do
        if [[ -f "/etc/systemd/system/${service}.service" ]]; then
            sudo systemctl enable "${service}.service" || error "Failed to enable ${service}"
            log "  Enabled ${service}"
        fi
    done
}

# ─── CLI Convenience Scripts ──────────────────────────────────────────────────

install_cli_tools() {
    log "Installing CLI convenience scripts..."

    local bin_dir="$NOVA_HOME/bin"
    mkdir -p "$bin_dir"

    # nova-status
    cat > "$bin_dir/nova-status" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail

echo "NOVA OS Service Status"
echo "═════════════════════════════════════════"
for service in nova-core nova-voice nova-screen nova-exec nova-utility nova-performance nova-upgrade; do
    status=$(systemctl is-active "$service" 2>/dev/null || echo "unknown")
    enabled=$(systemctl is-enabled "$service" 2>/dev/null || echo "unknown")
    printf "  %-15s  active: %-10s  enabled: %s\n" "$service" "$status" "$enabled"
done
echo ""
echo "Ollama: $(systemctl is-active ollama 2>/dev/null || echo 'unknown')"
echo ""
EOF
    chmod +x "$bin_dir/nova-status"

    # nova-logs
    cat > "$bin_dir/nova-logs" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail

SERVICE="${1:-nova-core}"
exec journalctl -u "$SERVICE" -f
EOF
    chmod +x "$bin_dir/nova-logs"

    # Ensure bin is on PATH via ~/.profile or ~/.bashrc
    local path_line='export PATH="/opt/nova/bin:$PATH"'
    if ! grep -q "$path_line" ~/.bashrc 2>/dev/null; then
        echo "$path_line" >> ~/.bashrc
        log "  Added /opt/nova/bin to PATH in ~/.bashrc"
    fi

    log "  CLI tools installed in $bin_dir"
}

# ─── Permissions ──────────────────────────────────────────────────────────────

set_permissions() {
    log "Setting permissions..."
    sudo chown -R "$NOVA_USER:$NOVA_USER" "$NOVA_HOME"
    log "  Ownership set to $NOVA_USER for $NOVA_HOME"
}

# ─── Verification ──────────────────────────────────────────────────────────────

verify_setup() {
    log "Verifying NOVA setup..."

    local failed=0

    if [[ -d "$NOVA_HOME/venv" ]]; then
        log "  ✓ Virtual environment exists"
    else
        error "  ✗ Virtual environment missing"
        failed=1
    fi

    if [[ -f ~/.nova/nova.toml ]]; then
        log "  ✓ nova.toml configured"
    else
        error "  ✗ nova.toml missing"
        failed=1
    fi

    for service in nova-core nova-voice nova-screen nova-exec nova-utility nova-performance nova-upgrade; do
        if [[ -f "/etc/systemd/system/${service}.service" ]]; then
            log "  ✓ ${service}.service installed"
        else
            error "  ✗ ${service}.service missing"
            failed=1
        fi
    done

    if [[ "$failed" -eq 0 ]]; then
        log ""
        log "✓ NOVA services setup verified successfully."
    else
        log ""
        log "Some components are missing. Review the errors above."
    fi
}

# ─── Main ─────────────────────────────────────────────────────────────────────

main() {
    log "╔══════════════════════════════════════════════════╗"
    log "║   NOVA OS — Service Setup & systemd Enable        ║"
    log "╚══════════════════════════════════════════════════╝"
    log ""
    log "This script installs NOVA Python services, copies configs, and"
    log "installs systemd units so NOVA starts automatically on boot."
    log "Log file: $LOG_FILE"
    log ""

    check_root
    check_sudo
    check_prerequisites

    setup_nova_home
    setup_venv
    install_nova_packages
    setup_configs
    install_systemd_services
    enable_services
    install_cli_tools
    set_permissions
    verify_setup

    log ""
    log "✓ NOVA OS setup complete."
    log ""
    log "Start services now:"
    log "  sudo systemctl start nova-core nova-voice nova-screen nova-exec nova-utility nova-performance nova-upgrade"
    log ""
    log "Check status:"
    log "  nova-status"
    log ""
    log "View logs:"
    log "  nova-logs nova-core"
    log ""
    log "Reboot to start Hyprland via greetd."
    log ""
}

main "$@"
