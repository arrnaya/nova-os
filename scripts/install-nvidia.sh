#!/usr/bin/env bash
# install-nvidia.sh — NVIDIA Driver + CUDA Toolkit Setup for NOVA OS
# Installs the NVIDIA proprietary driver, CUDA 12.4, and cuDNN.
# A reboot is required after this script completes.

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
LOG_FILE="/tmp/nova-install-nvidia.log"
CUDA_VERSION="12-4"
DRIVER_VERSION="570"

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

check_gpu() {
    log "Detecting NVIDIA GPU..."
    if ! lspci | grep -i nvidia &>/dev/null; then
        fail "No NVIDIA GPU detected. This script is for NVIDIA hardware only."
    fi

    local gpu_name
    gpu_name="$(lspci | grep -i nvidia | head -n1 | sed 's/.*\[//;s/\].*//')"
    log "GPU detected: $gpu_name"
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

# ─── Disable Nouveau ──────────────────────────────────────────────────────────

disable_nouveau() {
    log "Disabling nouveau driver..."
    local blacklist_file="/etc/modprobe.d/blacklist-nouveau.conf"

    if [[ ! -f "$blacklist_file" ]]; then
        sudo tee "$blacklist_file" << 'EOF'
blacklist nouveau
options nouveau modeset=0
EOF
        log "Nouveau blacklisted."
    else
        log "Nouveau already blacklisted."
    fi

    # Rebuild initramfs
    sudo update-initramfs -u || fail "Failed to update initramfs"
}

# ─── NVIDIA Repository ───────────────────────────────────────────────────────

add_nvidia_repo() {
    log "Adding NVIDIA CUDA repository..."

    local keyring_deb="cuda-keyring_1.1-1_amd64.deb"
    local keyring_url="https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/x86_64/${keyring_deb}"

    if [[ ! -f "/tmp/$keyring_deb" ]]; then
        wget -q --show-progress "$keyring_url" -P /tmp/ || fail "Failed to download CUDA keyring"
    fi

    sudo dpkg -i "/tmp/$keyring_deb" || fail "Failed to install CUDA keyring"
    sudo apt update -y || fail "apt update failed after adding NVIDIA repo"
}

# ─── Install Driver & CUDA ────────────────────────────────────────────────────

install_driver_and_cuda() {
    log "Installing NVIDIA driver ${DRIVER_VERSION} and CUDA ${CUDA_VERSION}..."
    log "This may take 10-20 minutes depending on your connection."

    sudo apt install -y \
        "nvidia-driver-${DRIVER_VERSION}" \
        "cuda-toolkit-${CUDA_VERSION}" \
        "libcudnn9-cuda-12" \
        || fail "NVIDIA driver/CUDA installation failed"
}

# ─── Post-Install Verification ────────────────────────────────────────────────

verify_installation() {
    log "Verifying NVIDIA installation..."

    if command -v nvidia-smi &>/dev/null; then
        log "nvidia-smi found."
        nvidia-smi | tee -a "$LOG_FILE" || true
    else
        error "nvidia-smi not found. Driver may not be loaded yet."
    fi

    if command -v nvcc &>/dev/null; then
        log "nvcc found."
        nvcc --version | tee -a "$LOG_FILE" || true
    else
        error "nvcc not found. CUDA may need PATH update."
    fi

    # Check CUDA environment
    local cuda_path="/usr/local/cuda"
    if [[ -d "$cuda_path" ]]; then
        log "CUDA directory found: $cuda_path"
    fi
}

# ─── Environment Setup ──────────────────────────────────────────────────────

setup_environment() {
    log "Configuring CUDA environment variables..."
    local env_file="/etc/profile.d/cuda.sh"

    if [[ ! -f "$env_file" ]]; then
        sudo tee "$env_file" << 'EOF'
# CUDA environment for NOVA OS
export PATH=/usr/local/cuda/bin:${PATH}
export LD_LIBRARY_PATH=/usr/local/cuda/lib64:${LD_LIBRARY_PATH}
EOF
        log "CUDA environment variables set in $env_file"
    fi
}

# ─── Main ─────────────────────────────────────────────────────────────────────

main() {
    log "╔══════════════════════════════════════════════════╗"
    log "║   NOVA OS — NVIDIA + CUDA Setup                  ║"
    log "╚══════════════════════════════════════════════════╝"
    log ""
    log "This script installs NVIDIA drivers and CUDA 12.4."
    log "A reboot is REQUIRED after this script completes."
    log "Log file: $LOG_FILE"
    log ""

    check_root
    check_sudo
    check_gpu

    disable_nouveau
    add_nvidia_repo
    install_driver_and_cuda
    setup_environment
    verify_installation

    log ""
    log "✓ NVIDIA driver and CUDA installation complete."
    log ""
    log "═══════════════════════════════════════════════════════"
    log "IMPORTANT: A REBOOT IS REQUIRED before using the GPU."
    log "═══════════════════════════════════════════════════════"
    log ""
    log "After reboot, verify with:  nvidia-smi"
    log ""
    log "Next step:  scripts/install-ollama.sh"
    log ""
}

main "$@"
