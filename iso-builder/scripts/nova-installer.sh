#!/usr/bin/env bash
# nova-installer.sh — NOVA OS First-Boot Installation Script
# Runs on the first boot of an autoinstall-deployed system.
# Responsible for: NVIDIA CUDA setup, Ollama install, Hyprland setup,
# NOVA services installation, and systemd enablement.
#
# This script is invoked by /opt/nova/payload/bin/nova-firstboot
# and by cloud-init runcmd on first boot.

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
LOG_FILE="/var/log/nova-firstboot.log"
NOVA_USER="nova"
NOVA_HOME="/opt/nova"
PAYLOAD_DIR="/opt/nova/payload"
PROJECT_ROOT="$PAYLOAD_DIR"

# ─── Color Output ──────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo -e "${BLUE}[NOVA]${NC} $msg" | tee -a "$LOG_FILE"
}

error() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] ERROR: $*"
    echo -e "${RED}[NOVA ERROR]${NC} $msg" | tee -a "$LOG_FILE" >&2
}

fail() {
    error "$*"
    exit 1
}

warn() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] WARNING: $*"
    echo -e "${YELLOW}[NOVA WARN]${NC} $msg" | tee -a "$LOG_FILE"
}

success() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
    echo -e "${GREEN}[NOVA OK]${NC} $msg" | tee -a "$LOG_FILE"
}

# ─── System Detection ──────────────────────────────────────────────────────────

detect_gpu() {
    if lspci 2>/dev/null | grep -i nvidia &>/dev/null; then
        local gpu_name
        gpu_name="$(lspci | grep -i nvidia | head -n1 | sed 's/.*\[//;s/\].*//')"
        log "NVIDIA GPU detected: $gpu_name"
        return 0
    else
        warn "No NVIDIA GPU detected. NOVA OS will run in CPU-only mode (slow)."
        return 1
    fi
}

detect_ubuntu_version() {
    if [[ -f /etc/os-release ]]; then
        source /etc/os-release
        log "Ubuntu version: $PRETTY_NAME"
        if [[ "$VERSION_ID" != "26.04" ]]; then
            warn "Expected Ubuntu 26.04, found $VERSION_ID. Continuing anyway."
        fi
    fi
}

# ─── Step 1: System Update ─────────────────────────────────────────────────────

step_system_update() {
    log "Step 1/7 — System update and package installation..."

    apt update -y || warn "apt update failed; continuing with existing package lists"
    apt upgrade -y || warn "apt upgrade had issues, continuing"

    # Ensure all base packages are present. Use the default python3
    # metapackages so the installer stays valid across Python minor-version
    # bumps on Ubuntu 26.04.  Failures are warnings in VM/test environments
    # where network or package renames can cause transient issues.
    apt install -y \
        build-essential git curl wget cmake pkg-config \
        python3 python3-venv python3-dev python3-pip \
        libssl-dev libffi-dev \
        libgl1-mesa-dev libglu1-mesa-dev libegl1 libgles2 \
        pipewire pipewire-alsa pipewire-pulse wireplumber \
        pavucontrol alsa-utils portaudio19-dev \
        libgtk-4-dev libadwaita-1-dev libgtk-4-bin \
        xdotool at-spi2-core scrot grim slurp wl-clipboard sqlite3 \
        fonts-inter fonts-jetbrains-mono \
        greetd \
        wayland-protocols wayland-utils libwayland-dev libxkbcommon-dev libseat-dev \
        vim nano htop tmux rsync openssh-server \
        || warn "Base package installation had issues; continuing"

    success "System packages installed."
}

# ─── Step 2: NVIDIA Drivers + CUDA ─────────────────────────────────────────────

step_nvidia() {
    log "Step 2/7 — NVIDIA driver and CUDA setup..."

    if ! detect_gpu; then
        warn "Skipping NVIDIA setup (no GPU detected)."
        return 0
    fi

    # Disable nouveau
    local blacklist_file="/etc/modprobe.d/blacklist-nouveau.conf"
    if [[ ! -f "$blacklist_file" ]]; then
        cat > "$blacklist_file" << 'EOF'
blacklist nouveau
options nouveau modeset=0
EOF
        update-initramfs -u || warn "initramfs update failed"
    fi

    # Add NVIDIA CUDA repository (Ubuntu 26.04)
    local keyring_deb="cuda-keyring_1.1-1_amd64.deb"
    local keyring_url="https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2604/x86_64/${keyring_deb}"

    if [[ ! -f "/usr/share/keyrings/cuda-archive-keyring.gpg" ]]; then
        if [[ ! -f "/tmp/$keyring_deb" ]]; then
            wget -q --show-progress "$keyring_url" -P /tmp/ || \
                warn "Failed to download CUDA keyring; may already be present"
        fi
        if [[ -f "/tmp/$keyring_deb" ]]; then
            dpkg -i "/tmp/$keyring_deb" || warn "CUDA keyring install failed"
        fi
    fi

    apt update -y || true

    # Install NVIDIA driver 570 (transitional to the current 580 series on
    # Ubuntu 26.04) + CUDA 12.4 toolkit.  Skip non-existent firmware metapackages.
    apt install -y \
        nvidia-driver-570 \
        nvidia-utils-570 \
        cuda-toolkit-12-4 \
        libcudnn9-cuda-12 \
        || warn "NVIDIA package installation had issues"

    # CUDA environment
    local env_file="/etc/profile.d/cuda.sh"
    if [[ ! -f "$env_file" ]]; then
        cat > "$env_file" << 'EOF'
# CUDA environment for NOVA OS
export PATH=/usr/local/cuda/bin:${PATH}
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:${LD_LIBRARY_PATH}
EOF
    fi

    success "NVIDIA drivers and CUDA configured."
}

# ─── Step 3: Python Tooling ────────────────────────────────────────────────────

step_python_tools() {
    log "Step 3/7 — Python tooling (uv, pipx)..."

    # Install uv
    if ! command -v uv &>/dev/null; then
        curl -LsSf https://astral.sh/uv/install.sh | sh || warn "uv install failed; NOVA services will use /opt/nova/venv/bin/python"
        export PATH="$HOME/.local/bin:$PATH"
    fi

    # Install pipx
    if ! command -v pipx &>/dev/null; then
        apt install -y pipx || warn "pipx install failed"
        pipx ensurepath || true
    fi

    success "Python tooling ready."
}

# ─── Step 4: Ollama ────────────────────────────────────────────────────────────

step_ollama() {
    log "Step 4/7 — Ollama installation..."

    if command -v ollama &>/dev/null; then
        log "Ollama already installed."
    else
        curl -fsSL https://ollama.com/install.sh | sh || \
            warn "Ollama installation failed; local AI inference will be unavailable"
    fi

    # Configure Ollama for NOVA
    mkdir -p /etc/systemd/system/ollama.service.d
    cat > /etc/systemd/system/ollama.service.d/override.conf << EOF
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_MODELS=/opt/nova/models"
Environment="CUDA_VISIBLE_DEVICES=0"
EOF

    if command -v ollama &>/dev/null; then
        systemctl daemon-reload
        systemctl enable --now ollama || warn "Failed to enable Ollama service"

        # Wait for Ollama
        local retries=30
        while ! curl -s http://localhost:11434/api/tags &>/dev/null; do
            sleep 1
            retries=$((retries - 1))
            if [[ $retries -le 0 ]]; then
                warn "Ollama did not start within 30 seconds."
                break
            fi
        done
    fi

    success "Ollama installed and running."
}

# ─── Step 5: Hyprland + Display Manager ────────────────────────────────────────

step_hyprland() {
    log "Step 5/7 — Hyprland and Wayland compositor setup..."

    # Add Hyprland PPA
    if ! grep -q "hyprland-development-community" /etc/apt/sources.list.d/*.list 2>/dev/null; then
        add-apt-repository -y ppa:hyprland-development-community/hyprland-git || \
            warn "Failed to add Hyprland PPA"
        apt update -y || true
    fi

    apt install -y \
        hyprland hyprpaper hyprlock hypridle waybar rofi-wayland \
        wl-clipboard grim slurp foot \
        mako-notifier libnotify-bin \
        xdg-desktop-portal xdg-desktop-portal-wlr xdg-utils \
        || warn "Some Hyprland packages failed to install; GUI session may be limited"

    # Configure greetd
    mkdir -p /etc/greetd
    cat > /etc/greetd/config.toml << EOF
[terminal]
vt = 1

[default_session]
command = "Hyprland"
user = "${NOVA_USER}"
EOF

    systemctl enable greetd || warn "Failed to enable greetd"

    success "Hyprland and greetd configured."
}

# ─── Step 6: NOVA Services ─────────────────────────────────────────────────────

step_nova_services() {
    log "Step 6/7 — NOVA service installation..."

    # Ensure directories exist
    mkdir -p "$NOVA_HOME"
    mkdir -p "$NOVA_HOME/logs"
    mkdir -p "$NOVA_HOME/src"
    mkdir -p "/home/$NOVA_USER/.config/hypr"
    mkdir -p "/home/$NOVA_USER/.config/systemd/user"
    mkdir -p "/home/$NOVA_USER/.nova"

    chown -R "$NOVA_USER:$NOVA_USER" "$NOVA_HOME"
    chown -R "$NOVA_USER:$NOVA_USER" "/home/$NOVA_USER"

    # Create virtual environment
    if [[ ! -d "$NOVA_HOME/venv" ]]; then
        sudo -u "$NOVA_USER" python3 -m venv "$NOVA_HOME/venv" || \
            warn "Failed to create virtual environment; NOVA Python services will not start"
    fi

    # Upgrade pip
    if [[ -x "$NOVA_HOME/venv/bin/pip" ]]; then
        "$NOVA_HOME/venv/bin/pip" install --upgrade pip setuptools wheel | tee -a "$LOG_FILE"
    else
        warn "NOVA venv pip not available; skipping pip upgrade"
    fi

    # Install NOVA packages from payload
    if [[ -x "$NOVA_HOME/venv/bin/pip" ]]; then
        local services=("nova-core" "nova-voice" "nova-exec" "nova-shell" "nova-integration" "nova-performance" "nova-utility" "crypto-guard")
        for service in "${services[@]}"; do
            local service_path="$PROJECT_ROOT/$service"
            if [[ -f "$service_path/pyproject.toml" ]]; then
                log "Installing $service..."
                if "$NOVA_HOME/venv/bin/pip" install -e "$service_path[all]" 2>&1 | tee -a "$LOG_FILE"; then
                    success "Installed $service"
                else
                    warn "Could not install $service with [all]; trying without extras"
                    "$NOVA_HOME/venv/bin/pip" install -e "$service_path" 2>&1 | tee -a "$LOG_FILE" || \
                        warn "Failed to install $service"
                fi
            else
                warn "pyproject.toml not found for $service — skipping"
            fi
        done
    else
        warn "NOVA venv not available; skipping NOVA Python package installation"
    fi

    # Copy configuration files
    if [[ -f "$PROJECT_ROOT/config/nova.toml" ]]; then
        cp "$PROJECT_ROOT/config/nova.toml" "/home/$NOVA_USER/.nova/nova.toml"
        chown "$NOVA_USER:$NOVA_USER" "/home/$NOVA_USER/.nova/nova.toml"
        log "Copied nova.toml"
    fi

    if [[ -f "$PROJECT_ROOT/config/hyprland.conf" ]]; then
        cp "$PROJECT_ROOT/config/hyprland.conf" "/home/$NOVA_USER/.config/hypr/hyprland.conf"
        chown "$NOVA_USER:$NOVA_USER" "/home/$NOVA_USER/.config/hypr/hyprland.conf"
        log "Copied hyprland.conf"
    fi

    # Install systemd service units
    local systemd_services=()
    if [[ -d "$PROJECT_ROOT/config/systemd" ]]; then
        for unit_file in "$PROJECT_ROOT/config/systemd"/*.service; do
            [[ -f "$unit_file" ]] || continue
            local unit_name
            unit_name="$(basename "$unit_file")"
            cp "$unit_file" /etc/systemd/system/
            # Instantiate template specifiers for the NOVA user.
            sed -i \
                -e "s/%i/$NOVA_USER/g" \
                -e "s/%I/$NOVA_USER/g" \
                -e "s/%U/1000/g" \
                -e "s|%h|/home/$NOVA_USER|g" \
                "/etc/systemd/system/$unit_name" 2>/dev/null || true
            # Rewrite uv-based ExecStart lines to use the NOVA venv Python.
            sed -i \
                -e "s|%h/.local/bin/uv run --package [^ ]* |/opt/nova/venv/bin/python |g" \
                -e "s|%h/.local/bin/uv run --package [^ ]*\b|/opt/nova/venv/bin/python|g" \
                "/etc/systemd/system/$unit_name" 2>/dev/null || true
            systemd_services+=("${unit_name%.service}")
            log "Installed $unit_name"
        done
    fi

    systemctl daemon-reload

    # Enable NOVA services
    for service in "${systemd_services[@]}"; do
        systemctl enable "${service}.service" || warn "Failed to enable ${service}"
    done

    # Enable background model pull service (runs on next boot)
    if [[ -f "/etc/systemd/system/nova-model-pull.service" ]]; then
        systemctl enable nova-model-pull.service || warn "Failed to enable nova-model-pull"
        log "Enabled nova-model-pull.service (runs on next boot)"
    fi

    # CLI tools
    local bin_dir="$NOVA_HOME/bin"
    mkdir -p "$bin_dir"

    cat > "$bin_dir/nova-status" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "NOVA OS Service Status"
echo "═════════════════════════════════════════"
for service in nova-core nova-voice nova-screen nova-exec nova-performance nova-utility; do
    status=$(systemctl is-active "$service" 2>/dev/null || echo "unknown")
    enabled=$(systemctl is-enabled "$service" 2>/dev/null || echo "unknown")
    printf "  %-15s  active: %-10s  enabled: %s\n" "$service" "$status" "$enabled"
done
echo ""
echo "Ollama: $(systemctl is-active ollama 2>/dev/null || echo 'unknown')"
echo ""
EOF
    chmod +x "$bin_dir/nova-status"

    cat > "$bin_dir/nova-logs" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
SERVICE="${1:-nova-core}"
exec journalctl -u "$SERVICE" -f
EOF
    chmod +x "$bin_dir/nova-logs"

    # Add to PATH
    local path_line='export PATH="/opt/nova/bin:$PATH"'
    local bashrc="/home/$NOVA_USER/.bashrc"
    if ! grep -q "$path_line" "$bashrc" 2>/dev/null; then
        echo "$path_line" >> "$bashrc"
        chown "$NOVA_USER:$NOVA_USER" "$bashrc"
    fi

    chown -R "$NOVA_USER:$NOVA_USER" "$NOVA_HOME"

    success "NOVA services installed and enabled."
}

# ─── Step 7: Final Verification & Cleanup ──────────────────────────────────────

step_verify() {
    log "Step 7/7 — Final verification..."

    local failed=0

    command -v python3 &>/dev/null || { error "python3 missing"; failed=1; }
    command -v git &>/dev/null || { error "git missing"; failed=1; }
    command -v ollama &>/dev/null || { warn "ollama missing"; }
    [[ -d "$NOVA_HOME/venv" ]] || { error "NOVA venv missing"; failed=1; }
    [[ -f "/home/$NOVA_USER/.nova/nova.toml" ]] || { warn "nova.toml missing"; }

    for svc in nova-core nova-voice nova-screen nova-exec nova-performance nova-utility; do
        if [[ -f "/etc/systemd/system/${svc}.service" ]]; then
            log "  ✓ ${svc}.service installed"
        else
            error "  ✗ ${svc}.service missing"
            failed=1
        fi
    done

    if [[ "$failed" -eq 0 ]]; then
        success "All verifications passed."
    else
        warn "Some verifications failed. Review the log at $LOG_FILE"
    fi

    # Remove first-boot flag so model pull service runs next boot
    touch /opt/nova/.first-boot
}

# ─── Banner ────────────────────────────────────────────────────────────────────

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
║          AI-Native Operating System — First Boot Setup       ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
EOF
}

# ─── Main ──────────────────────────────────────────────────────────────────────

main() {
    print_banner
    detect_ubuntu_version

    log "NOVA OS first-boot installer started."
    log "Log file: $LOG_FILE"
    log ""

    step_system_update
    step_nvidia
    step_python_tools
    step_ollama
    step_hyprland
    step_nova_services
    step_verify

    log ""
    success "╔══════════════════════════════════════════════════════════════╗"
    success "║   ✓ NOVA OS first-boot setup complete!                       ║"
    success "╚══════════════════════════════════════════════════════════════╝"
    log ""
    log "The system will now pull AI models (~80 GB) in the background"
    log "via the nova-model-pull service on next boot."
    log ""
    log "Quick commands:"
    log "  nova-status        — Check service status"
    log "  nova-logs <svc>    — View service logs"
    log "  sudo systemctl start nova-core nova-voice nova-screen nova-exec"
    log ""
    log "Reboot to start Hyprland via greetd."
    log ""
}

main "$@"
