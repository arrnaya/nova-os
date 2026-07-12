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

log "Installing NVIDIA driver $NVIDIA_VERSION and CUDA $CUDA_VERSION..."

KEYRING_DEB="cuda-keyring_1.1-1_all.deb"
if chroot "$ROOTFS" wget -q "https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2604/x86_64/$KEYRING_DEB" -O "/tmp/$KEYRING_DEB"; then
    chroot "$ROOTFS" dpkg -i "/tmp/$KEYRING_DEB" || true

    # The cuda-keyring package already drops a signed source file.
    # Only create a fallback entry if it is missing for some reason.
    if ! ls "$ROOTFS/etc/apt/sources.list.d"/cuda*.list >/dev/null 2>&1; then
        cat > "$ROOTFS/etc/apt/sources.list.d/cuda.list" <<EOF
deb [signed-by=/usr/share/keyrings/cuda-archive-keyring.gpg] https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2604/x86_64/ /
EOF
    fi

    chroot "$ROOTFS" apt-get update

    apt_install_with_fallbacks "NVIDIA/CUDA stack" \
        "nvidia-driver-${NVIDIA_VERSION}" \
        "nvidia-utils-${NVIDIA_VERSION}" \
        "cuda-toolkit-${CUDA_VERSION}" \
        "libcudnn9-cuda-${CUDA_VERSION%%-*}"
else
    warn "Could not download CUDA keyring; skipping NVIDIA/CUDA installation"
fi

# Blacklist nouveau
cat > "$ROOTFS/etc/modprobe.d/blacklist-nouveau.conf" <<'EOF'
blacklist nouveau
options nouveau modeset=0
EOF

# CUDA env
cat > "$ROOTFS/etc/profile.d/cuda.sh" <<'EOF'
# CUDA environment for NOVA OS
export PATH=/usr/local/cuda/bin:${PATH}
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:${LD_LIBRARY_PATH}
EOF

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

chroot "$ROOTFS" systemctl enable greetd || warn "Could not enable greetd"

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
for subdir in nova-core nova-voice nova-screen nova-exec nova-shell; do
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

echo "Downloading AI models in the background..."
(
    ollama pull llama3.3:70b-instruct-q4_K_M || true
    ollama pull llama3.2:3b-instruct-q8_0 || true
    ollama pull qwen2.5-coder:32b-instruct-q4_K_M || true
    ollama pull llava:34b-v1.6-q4_K_M || true
    ollama pull nomic-embed-text || true
) &

if [[ -d /opt/nova/src ]]; then
    echo "Installing NOVA services..."
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-core 2>/dev/null || true
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-voice 2>/dev/null || true
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-exec 2>/dev/null || true
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-shell 2>/dev/null || true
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
