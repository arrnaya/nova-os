#!/usr/bin/env bash
# 02-chroot-install.sh — Install NOVA OS stack inside a chroot
# Usage: ./02-chroot-install.sh <squashfs-dir> [version]

set -euo pipefail

ROOTFS="${1:-}"
NOVA_VERSION="${2:-1.0.0}"
UBUNTU_CODENAME="${UBUNTU_CODENAME:-resolute}"

# Auto-select sensible defaults for Ubuntu 26.04 (Resolute)
if [[ "$UBUNTU_CODENAME" == "resolute" ]]; then
    PYTHON_VERSION="${PYTHON_VERSION:-3.14}"
    NVIDIA_VERSION="${NVIDIA_VERSION:-570}"
    # Ubuntu 26.04 currently ships the NVIDIA 580 driver series and CUDA 12.4.
    # The -570 metapackages are transitional to -580; nvidia-cuda-toolkit is the
    # Ubuntu archive name for the full CUDA toolkit stack.
    CUDA_VERSION="${CUDA_VERSION:-12-4}"
else
    PYTHON_VERSION="${PYTHON_VERSION:-3.13}"
    NVIDIA_VERSION="${NVIDIA_VERSION:-570}"
    CUDA_VERSION="${CUDA_VERSION:-12-4}"
fi

log() { echo "[$(date '+%H:%M:%S')] $*"; }
fail() { echo "[ERROR] $*" >&2; exit 1; }
warn() { echo "[WARN] $*" >&2; }

[[ -n "$ROOTFS" ]] || fail "Usage: $0 <squashfs-dir> [version]"
[[ -d "$ROOTFS" ]] || fail "Rootfs directory not found: $ROOTFS"

# ─── Prepare Chroot ───────────────────────────────────────────────────────────

log "Preparing chroot environment..."

# Copy DNS resolution (handle symlink)
if [[ -L "$ROOTFS/etc/resolv.conf" ]] || [[ -f "$ROOTFS/etc/resolv.conf" ]]; then
    rm -f "$ROOTFS/etc/resolv.conf"
fi
cp /etc/resolv.conf "$ROOTFS/etc/resolv.conf"

# Mount virtual filesystems
mountpoint -q "$ROOTFS/proc" || mount -t proc proc "$ROOTFS/proc"
mountpoint -q "$ROOTFS/sys"  || mount -t sysfs sysfs "$ROOTFS/sys"
mountpoint -q "$ROOTFS/dev"  || mount -t devtmpfs devtmpfs "$ROOTFS/dev"
mountpoint -q "$ROOTFS/run"  || mount -t tmpfs -o mode=0755 tmpfs "$ROOTFS/run"

# ─── Cleanup on Exit ──────────────────────────────────────────────────────────

cleanup() {
    log "Cleaning up chroot mounts..."
    umount -l "$ROOTFS/proc" 2>/dev/null || true
    umount -l "$ROOTFS/sys"  2>/dev/null || true
    umount -l "$ROOTFS/dev"  2>/dev/null || true
    umount -l "$ROOTFS/run"  2>/dev/null || true
}
trap cleanup EXIT

# ─── Helpers ──────────────────────────────────────────────────────────────────

# Try to install packages; on failure try fallbacks one-by-one.
apt_install_with_fallbacks() {
    local label="$1"
    shift
    local primary=("$@")

    log "Installing $label..."
    if chroot "$ROOTFS" apt-get install -y --no-install-recommends "${primary[@]}"; then
        return 0
    fi

    warn "Primary $label package set failed; trying fallbacks individually"
    local pkg
    for pkg in "$@"; do
        # Skip versioned metapackages that clearly don't exist for this release
        case "$pkg" in
            cuda-toolkit-13-3) pkg="cuda-toolkit-12-4" ;;
            cuda-toolkit-12-4) pkg="nvidia-cuda-toolkit" ;;
            libcudnn9-cuda-13) pkg="libcudnn9-cuda-12" ;;
            libcudnn9-cuda-12) pkg="" ;;
            rofi-wayland)      pkg="rofi" ;;
        esac
        [[ -z "$pkg" ]] && continue
        chroot "$ROOTFS" apt-get install -y --no-install-recommends "$pkg" || warn "Could not install $pkg"
    done
}

# ─── APT Configuration ────────────────────────────────────────────────────────

log "Configuring APT sources for Ubuntu 26.04 ($UBUNTU_CODENAME)..."

# Ubuntu 26.04 ships DEB822-format sources in /etc/apt/sources.list.d/*.sources
# and may include a file:/cdrom entry. Remove them so our sources.list is authoritative.
rm -f "$ROOTFS/etc/apt/sources.list.d"/*.sources
rm -f "$ROOTFS/etc/apt/sources.list.d"/*.list
rm -f "$ROOTFS/etc/apt/sources.list"/*

cat > "$ROOTFS/etc/apt/sources.list" <<EOF
# NOVA OS APT sources — Ubuntu 26.04 LTS
deb http://archive.ubuntu.com/ubuntu $UBUNTU_CODENAME main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu ${UBUNTU_CODENAME}-updates main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu ${UBUNTU_CODENAME}-security main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu ${UBUNTU_CODENAME}-backports main restricted universe multiverse
EOF

mkdir -p "$ROOTFS/etc/apt/sources.list.d"

# ─── Base Packages ────────────────────────────────────────────────────────────

log "Installing base packages..."

chroot "$ROOTFS" apt-get update

chroot "$ROOTFS" apt-get install -y --no-install-recommends \
    build-essential git curl wget cmake pkg-config \
    libssl-dev libffi-dev libgl1-mesa-dev libglu1-mesa-dev \
    "python${PYTHON_VERSION}" "python${PYTHON_VERSION}-venv" "python${PYTHON_VERSION}-dev" \
    python3-pip python3-venv \
    pipewire pipewire-alsa pipewire-pulse pipewire-jack \
    wireplumber pavucontrol alsa-utils portaudio19-dev \
    libgtk-4-dev libadwaita-1-dev libgtk-4-bin \
    xdotool at-spi2-core grim slurp wl-clipboard \
    jq unzip sqlite3 \
    fonts-inter fonts-jetbrains-mono \
    network-manager openssh-server rsync htop \
    linux-firmware locales \
    gnupg ca-certificates || {
        warn "Base package install had errors; continuing with available packages"
    }

# ─── NVIDIA + CUDA ────────────────────────────────────────────────────────────
# NOTE: NVIDIA drivers are NOT pre-installed in the squashfs.  Pre-installing
# them here caused Subiquity's in-target kernel installation to fail because
# nvidia-dkms tried to build modules for the kernel being installed, and the
# daily ISO signing key was not available.  NVIDIA/CUDA setup is performed on
# first boot by /opt/nova/payload/scripts/nova-installer.sh, which detects an
# NVIDIA GPU and installs the correct driver version for the running kernel.
# This also makes the installer work on CPU-only systems and VMs.

log "Skipping NVIDIA/CUDA pre-install in chroot (installed on first boot if GPU present)"

# ─── Wayland + Hyprland ───────────────────────────────────────────────────────

log "Installing Wayland compositor and tools..."

apt_install_with_fallbacks "Wayland/Hyprland stack" \
    hyprland hyprpaper hyprlock hypridle \
    waybar rofi-wayland wl-clipboard \
    foot mako-notifier libnotify-bin \
    xdg-desktop-portal xdg-desktop-portal-wlr xdg-utils \
    greetd

# greetd config for Hyprland
mkdir -p "$ROOTFS/etc/greetd"
cat > "$ROOTFS/etc/greetd/config.toml" <<'EOF'
[terminal]
vt = 1

[default_session]
command = "Hyprland"
user = "nova"
EOF

systemctl --root="$ROOTFS" enable greetd || warn "Could not enable greetd"

# ─── Python Stack ─────────────────────────────────────────────────────────────

log "Setting up Python stack..."

chroot "$ROOTFS" bash -c 'curl -LsSf https://astral.sh/uv/install.sh | UV_INSTALL_DIR=/usr/local/bin sh' || warn "uv installation failed"

chroot "$ROOTFS" "python${PYTHON_VERSION}" -m venv /opt/nova/venv || warn "Could not create /opt/nova/venv"
if [[ -x "$ROOTFS/opt/nova/venv/bin/pip" ]]; then
    chroot "$ROOTFS" /opt/nova/venv/bin/pip install --upgrade pip setuptools wheel || true

    # Pre-install core deps
    chroot "$ROOTFS" /opt/nova/venv/bin/pip install \
        "fastapi>=0.115" "uvicorn[standard]" "websockets>=14" \
        "pydantic>=2.10" "pydantic-settings>=2.7" \
        "httpx>=0.28" "numpy>=2.2" "pillow>=11" \
        "sqlalchemy>=2.0" "chromadb>=0.6" \
        "langchain>=0.3" "langgraph>=0.2" || warn "Some Python deps failed to install"
fi

# ─── NOVA Payload ─────────────────────────────────────────────────────────────

log "Installing NOVA source payload into chroot..."

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

mkdir -p "$ROOTFS/opt/nova/src"
for subdir in nova-core nova-voice nova-screen nova-exec nova-shell nova-integration nova-performance nova-utility crypto-guard; do
    if [[ -d "$PROJECT_ROOT/$subdir" ]]; then
        rm -rf "$ROOTFS/opt/nova/src/$subdir"
        cp -a "$PROJECT_ROOT/$subdir" "$ROOTFS/opt/nova/src/"
    fi
done
for subdir in config scripts docs; do
    if [[ -d "$PROJECT_ROOT/$subdir" ]]; then
        rm -rf "$ROOTFS/opt/nova/$subdir"
        cp -a "$PROJECT_ROOT/$subdir" "$ROOTFS/opt/nova/"
    fi
done
[[ -f "$PROJECT_ROOT/install.sh" ]] && cp -a "$PROJECT_ROOT/install.sh" "$ROOTFS/opt/nova/"
[[ -f "$PROJECT_ROOT/Makefile" ]] && cp -a "$PROJECT_ROOT/Makefile" "$ROOTFS/opt/nova/"

# ─── Install NOVA Python Packages Inside Chroot ─────────────────────────────────

log "Installing NOVA Python services into /opt/nova/venv..."

NOVA_SERVICES=(
    "nova-core"
    "nova-voice"
    "nova-screen"
    "nova-exec"
    "nova-shell"
    "nova-integration"
    "nova-performance"
    "nova-utility"
    "crypto-guard"
)

if [[ -x "$ROOTFS/opt/nova/venv/bin/pip" ]]; then
    for svc in "${NOVA_SERVICES[@]}"; do
        if [[ -f "$ROOTFS/opt/nova/src/$svc/pyproject.toml" ]]; then
            log "  Installing $svc..."
            if chroot "$ROOTFS" /opt/nova/venv/bin/pip install -e "/opt/nova/src/$svc[all]" 2>/dev/null; then
                continue
            fi
            warn "Could not install $svc with [all]; trying without extras"
            if ! chroot "$ROOTFS" /opt/nova/venv/bin/pip install -e "/opt/nova/src/$svc"; then
                warn "Failed to install $svc"
            fi
        fi
    done
fi

# ─── Install NOVA systemd Units ─────────────────────────────────────────────────

log "Installing NOVA systemd service units..."

SYSTEMD_SRC="$PROJECT_ROOT/config/systemd"
SYSTEMD_DST="$ROOTFS/etc/systemd/system"
NOVA_USER="nova"
NOVA_UID="1000"
if [[ -d "$SYSTEMD_SRC" ]]; then
    mkdir -p "$SYSTEMD_DST"
    for unit in "$SYSTEMD_SRC/"*.service; do
        [[ -f "$unit" ]] || continue
        unit_name="$(basename "$unit")"
        cp -a "$unit" "$SYSTEMD_DST/$unit_name"
        # Instantiate template specifiers for the NOVA user so the units work
        # as concrete system services rather than requiring a systemd instance.
        sed -i \
            -e "s/%i/$NOVA_USER/g" \
            -e "s/%I/$NOVA_USER/g" \
            -e "s/%U/$NOVA_UID/g" \
            -e "s|%h|/home/$NOVA_USER|g" \
            "$SYSTEMD_DST/$unit_name"
        # Some units rely on uv from ~/.local/bin; rewrite to use the NOVA venv
        # so the services work on a fresh install without per-user uv setup.
        sed -i \
            -e "s|%h/.local/bin/uv run --package [^ ]* |/opt/nova/venv/bin/python |g" \
            -e "s|%h/.local/bin/uv run --package [^ ]*\b|/opt/nova/venv/bin/python|g" \
            "$SYSTEMD_DST/$unit_name"
    done
    # Use --root so symlinks are created in the chroot without requiring a
    # running systemd D-Bus bus inside the chroot.
    systemctl --root="$ROOTFS" daemon-reload || true
    for unit in "$SYSTEMD_DST/"*.service; do
        unit_name="$(basename "$unit")"
        systemctl --root="$ROOTFS" enable "$unit_name" || warn "Could not enable $unit_name"
    done
fi

# Systemd unit that runs the NOVA first-boot installer once.  This is more
# reliable than relying on cloud-init runcmd because Subiquity disables
# cloud-init after autoinstall.
cat > "$SYSTEMD_DST/nova-firstboot.service" <<'EOF'
[Unit]
Description=NOVA OS First-Boot Installer
After=network-online.target
Wants=network-online.target
ConditionPathExists=!/opt/nova/.first-boot-done

[Service]
Type=oneshot
ExecStart=/opt/nova/payload/bin/nova-firstboot
ExecStartPost=/bin/rm -f /opt/nova/.first-boot
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl --root="$ROOTFS" enable nova-firstboot.service || warn "Could not enable nova-firstboot.service"

# ─── System Configuration ─────────────────────────────────────────────────────

log "Applying system configuration..."

echo "nova-os" > "$ROOTFS/etc/hostname"

cat > "$ROOTFS/etc/hosts" <<'EOF'
127.0.0.1	localhost
127.0.1.1	nova-os
::1		localhost ip6-localhost ip6-loopback
EOF

chroot "$ROOTFS" locale-gen en_US.UTF-8 || true
cat > "$ROOTFS/etc/default/locale" <<'EOF'
LANG=en_US.UTF-8
LC_ALL=en_US.UTF-8
EOF

cat > "$ROOTFS/etc/default/keyboard" <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="us"
EOF

chroot "$ROOTFS" ln -sf /usr/share/zoneinfo/Etc/UTC /etc/localtime || true

# Skeleton user config
for subdir in .config/hypr .nova .config/systemd/user; do
    mkdir -p "$ROOTFS/etc/skel/$subdir"
done

# Kernel params for Wayland + NVIDIA
if [[ -f "$ROOTFS/etc/default/grub" ]]; then
    sed -i 's/GRUB_CMDLINE_LINUX_DEFAULT="\([^"]*\)"/GRUB_CMDLINE_LINUX_DEFAULT="\1 nvidia-drm.modeset=1 quiet splash"/' "$ROOTFS/etc/default/grub"
    chroot "$ROOTFS" update-grub || true
fi

# ─── First-Run Onboarding ─────────────────────────────────────────────────────

log "Installing first-run onboarding..."

cat > "$ROOTFS/usr/local/bin/nova-first-run" <<'NOVAEOF'
#!/usr/bin/env bash
set -euo pipefail

FLAG_FILE="$HOME/.nova/.first-run-complete"
[[ -f "$FLAG_FILE" ]] && exit 0

sudo usermod -aG render,video,audio,plugdev "$USER" 2>/dev/null || true

if ! command -v ollama &>/dev/null; then
    echo "Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh || true
fi

# NOTE: Large AI model downloads are intentionally NOT run automatically on
# first boot.  Pulling ~80 GB of models in the background can exhaust disk
# space, saturate network links, and cause OOM on memory-constrained systems.
# Users can pull models on demand with the helper script below.
cat > "$HOME/.nova/pull-models.sh" <<'PULLEOF'
#!/usr/bin/env bash
# Pull the default NOVA OS AI model set (~80 GB).
# Run this when you are ready to download models.
set -euo pipefail
for model in \
    llama3.3:70b-instruct-q4_K_M \
    llama3.2:3b-instruct-q8_0 \
    qwen2.5-coder:32b-instruct-q4_K_M \
    llava:34b-v1.6-q4_K_M \
    nomic-embed-text; do
    echo "Pulling $model..."
    ollama pull "$model"
done
echo "All models pulled."
PULLEOF
chmod +x "$HOME/.nova/pull-models.sh"
echo "AI model downloads skipped. Run ~/.nova/pull-models.sh to download ~80 GB of models when ready."

if [[ -d /opt/nova/src ]]; then
    echo "Installing NOVA services..."
    for svc in nova-core nova-voice nova-screen nova-exec nova-shell nova-integration nova-performance nova-utility crypto-guard; do
        if [[ -f /opt/nova/src/$svc/pyproject.toml ]]; then
            /opt/nova/venv/bin/pip install -e "/opt/nova/src/$svc" 2>/dev/null || true
        fi
    done
fi

systemctl --user enable pipewire pipewire-pulse wireplumber 2>/dev/null || true

mkdir -p "$HOME/.nova"
touch "$FLAG_FILE"

echo ""
echo "✓ NOVA OS first-run setup complete."
NOVAEOF

chmod +x "$ROOTFS/usr/local/bin/nova-first-run"

# systemd user service
mkdir -p "$ROOTFS/etc/systemd/user"
cat > "$ROOTFS/etc/systemd/user/nova-first-run.service" <<'EOF'
[Unit]
Description=NOVA OS First-Run Onboarding
After=graphical-session.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/nova-first-run
RemainAfterExit=yes

[Install]
WantedBy=default.target
EOF

# Profile trigger
cat > "$ROOTFS/etc/profile.d/nova-first-run.sh" <<'EOF'
#!/bin/sh
if [ -z "${NOVA_FIRST_RUN_DONE:-}" ] && [ -f /usr/local/bin/nova-first-run ]; then
    export NOVA_FIRST_RUN_DONE=1
    /usr/local/bin/nova-first-run >/dev/null 2>&1 &
fi
EOF

# ─── Cleanup ──────────────────────────────────────────────────────────────────

log "Cleaning up chroot..."

chroot "$ROOTFS" apt-get clean
chroot "$ROOTFS" apt-get autoclean

# Remove apt state that is rebuilt on first boot.  Stale lists/locks cause
# Subiquity to hit read-only filesystem I/O errors when it copies the live
# environment's apt state to the target.
rm -rf "$ROOTFS/var/lib/apt/lists"/*
rm -f "$ROOTFS/var/lib/apt/lists/lock"
rm -rf "$ROOTFS/var/lib/apt/lists/partial"/*
rm -rf "$ROOTFS/var/cache/apt/archives"/*
rm -rf "$ROOTFS/var/cache/apt/archives/partial"/*
rm -f "$ROOTFS/etc/apt/sources.list.d/cdrom.sources"

chroot "$ROOTFS" bash -c '
    rm -rf /tmp/* /var/tmp/* /var/log/* /root/.cache 2>/dev/null || true
    find /opt/nova -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find /var/log -type f -exec truncate -s 0 {} \; 2>/dev/null || true
'

log "✓ Chroot customization complete"
