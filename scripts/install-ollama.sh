#!/usr/bin/env bash
# install-ollama.sh — Ollama Installation + Model Pulls for NOVA OS
# Installs Ollama, configures it for GPU, and downloads all required models.
# This script requires ~80 GB of disk space and takes 1-3 hours depending on
# your internet connection.

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
LOG_FILE="/tmp/nova-install-ollama.log"
OLLAMA_MODELS_DIR="/opt/nova/models"

# Models to pull with their descriptions
declare -A MODELS=(
    ["llama3.3:70b-instruct-q4_K_M"]="Primary brain — 70B parameter model for general intelligence"
    ["llama3.2:3b-instruct-q8_0"]="Fast model — 3B for instant responses and simple tasks"
    ["qwen2.5-coder:32b-instruct-q4_K_M"]="Code specialist — 32B model for programming tasks"
    ["llava:34b-v1.6-q4_K_M"]="Vision model — understands screen content and images"
    ["nomic-embed-text:latest"]="Embeddings — for vector memory and semantic search"
)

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

check_prerequisites() {
    log "Checking prerequisites..."

    if ! command -v curl &>/dev/null; then
        fail "curl is required. Run scripts/install-base.sh first."
    fi

    # Check if NVIDIA GPU is available (Ollama works on CPU too, but GPU is recommended)
    if ! nvidia-smi &>/dev/null; then
        log "WARNING: NVIDIA GPU not detected. Ollama will run on CPU (much slower)."
        log "Run scripts/install-nvidia.sh first if you have an NVIDIA GPU."
        read -rp "Continue anyway? [y/N] " confirm
        [[ "$confirm" =~ ^[Yy]$ ]] || exit 0
    else
        log "GPU detected. Ollama will use CUDA acceleration."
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

# ─── Install Ollama ───────────────────────────────────────────────────────────

install_ollama() {
    log "Installing Ollama..."

    if command -v ollama &>/dev/null; then
        log "Ollama already installed at: $(which ollama)"
        ollama --version | tee -a "$LOG_FILE" || true
    else
        log "Downloading and installing Ollama..."
        curl -fsSL https://ollama.com/install.sh | sh || fail "Ollama installation failed"
        log "Ollama installed."
    fi
}

# ─── Configure Ollama for GPU ─────────────────────────────────────────────────

configure_ollama() {
    log "Configuring Ollama for GPU and NOVA paths..."

    sudo mkdir -p /etc/systemd/system/ollama.service.d

    sudo tee /etc/systemd/system/ollama.service.d/override.conf << EOF
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_MODELS=${OLLAMA_MODELS_DIR}"
Environment="CUDA_VISIBLE_DEVICES=0"
EOF

    sudo systemctl daemon-reload
    sudo systemctl enable --now ollama || fail "Failed to enable Ollama service"

    # Wait for Ollama to start
    log "Waiting for Ollama to start..."
    local retries=30
    while ! curl -s http://localhost:11434/api/tags &>/dev/null; do
        sleep 1
        retries=$((retries - 1))
        if [[ $retries -le 0 ]]; then
            fail "Ollama did not start within 30 seconds. Check: journalctl -u ollama -f"
        fi
    done
    log "Ollama is running on http://localhost:11434"
}

# ─── Pull Models ──────────────────────────────────────────────────────────────

pull_models() {
    log ""
    log "Pulling AI models. This will take 1-3 hours and requires ~80 GB of disk space."
    log ""

    local total=${#MODELS[@]}
    local current=0

    for model in "${!MODELS[@]}"; do
        current=$((current + 1))
        local desc="${MODELS[$model]}"
        log "[$current/$total] Pulling $model — $desc"

        if ollama list | grep -q "^${model%%:*}"; then
            log "  Model already present, skipping."
            continue
        fi

        ollama pull "$model" || error "Failed to pull $model — you can retry manually with: ollama pull $model"
    done

    log ""
    log "Model pull summary:"
    ollama list | tee -a "$LOG_FILE"
}

# ─── Create Custom NOVA Model ─────────────────────────────────────────────────

setup_nova_brain() {
    log "Creating NOVA custom model (nova-brain)..."

    local modelfile_dir="/opt/nova/models/modelfiles"
    sudo mkdir -p "$modelfile_dir"

    sudo tee "$modelfile_dir/nova-brain" << 'EOF'
FROM llama3.3:70b-instruct-q4_K_M

SYSTEM """
You are NOVA, the intelligence layer of a personal AI-native operating system.
You have complete access to the user's computer and can take actions on their behalf.

Your capabilities:
- Read and write files anywhere on the filesystem
- Control any application through accessibility APIs
- Browse the web and fill out forms
- Send emails and messages
- Execute code in a sandboxed environment
- Search your persistent memory of the user's history, preferences, and projects

Your operating principles:
1. Always prefer the simplest solution to achieve the user's intent
2. For irreversible actions (delete, send, publish), state exactly what you will do and wait for "yes"
3. Be concise in voice responses — 1-3 sentences max
4. You know the user's context (screen content, recent files, calendar) — use it
5. When uncertain about intent, ask one clarifying question, not multiple

Current context will be injected before each message in [CONTEXT] tags.
Available tools will be listed in [TOOLS] tags.
"""

PARAMETER temperature 0.3
PARAMETER top_p 0.9
PARAMETER num_ctx 32768
EOF

    # Create the custom model
    sudo ollama create nova-brain -f "$modelfile_dir/nova-brain" || \
        error "Failed to create nova-brain model. You can retry manually."

    log "NOVA brain model created."
}

# ─── Verification ──────────────────────────────────────────────────────────────

verify_models() {
    log "Verifying model availability..."

    local required_models=(
        "nova-brain"
        "llama3.2:3b-instruct-q8_0"
        "qwen2.5-coder:32b-instruct-q4_K_M"
        "llava:34b-v1.6-q4_K_M"
        "nomic-embed-text"
    )

    local missing=0
    for model in "${required_models[@]}"; do
        if ollama list | grep -q "^${model%%:*}"; then
            log "  ✓ $model"
        else
            error "  ✗ $model — NOT FOUND"
            missing=1
        fi
    done

    if [[ "$missing" -eq 1 ]]; then
        log ""
        log "Some models are missing. You can pull them manually with:"
        log "  ollama pull <model-name>"
    else
        log ""
        log "All required models are available."
    fi
}

# ─── Main ─────────────────────────────────────────────────────────────────────

main() {
    log "╔══════════════════════════════════════════════════╗"
    log "║   NOVA OS — Ollama + AI Models Setup              ║"
    log "╚══════════════════════════════════════════════════╝"
    log ""
    log "This script installs Ollama and downloads ~80 GB of AI models."
    log "Estimated time: 1-3 hours depending on your internet speed."
    log "Log file: $LOG_FILE"
    log ""

    check_root
    check_sudo
    check_prerequisites

    install_ollama
    configure_ollama
    pull_models
    setup_nova_brain
    verify_models

    log ""
    log "✓ Ollama and AI models setup complete."
    log ""
    log "Next steps:"
    log "  1. Run scripts/install-hyprland.sh (for the Wayland compositor)"
    log "  2. Run scripts/setup-nova.sh (to install and enable NOVA services)"
    log ""
}

main "$@"
