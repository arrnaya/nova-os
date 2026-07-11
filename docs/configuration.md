# NOVA OS Configuration Guide

> Complete reference for configuring NOVA OS services, models, privacy, and UI behavior.

---

## Table of Contents

1. [Configuration Files](#configuration-files)
2. [Main Config (`nova.toml`)](#main-config-novatoml)
3. [Environment Variables](#environment-variables)
4. [Service-Specific Config](#service-specific-config)
5. [Privacy Settings](#privacy-settings)
6. [Model Configuration](#model-configuration)
7. [Hyprland Integration](#hyprland-integration)
8. [Troubleshooting](#troubleshooting)

---

## Configuration Files

NOVA OS uses a layered configuration system:

| File | Purpose | Location |
|---|---|---|
| `config/nova.toml` | Main configuration file | `~/.nova/nova.toml` (after install) |
| `config/hyprland.conf` | Window manager settings | `~/.config/hypr/hyprland.conf` |
| `config/systemd/*.service` | systemd service definitions | `/etc/systemd/system/` |
| `config/ollama/modelfile/nova-brain` | Custom Ollama model | Managed by Ollama |

All configuration is loaded by `nova-core/src/nova_core/config.py` using Pydantic Settings. Values are resolved in this priority order:

1. **Environment variables** (highest priority)
2. **`~/.nova/nova.toml`** (user config)
3. **`config/nova.toml`** (repo default)
4. **Pydantic defaults** (lowest priority)

---

## Main Config (`nova.toml`)

```toml
# NOVA OS — Main Configuration File
# Location: ~/.nova/nova.toml

[core]
port = 8765                    # FastAPI port for nova-core
debug = false                  # Enable debug logging and stack traces
log_level = "INFO"             # DEBUG, INFO, WARNING, ERROR

[models]
primary = "nova-brain"              # Local 70B — conversational AI
fast = "llama3.2:3b-instruct-q8_0"  # Instant responses (<100ms)
code = "qwen2.5-coder:32b-instruct-q4_K_M"  # Code generation
vision = "llava:34b-v1.6-q4_K_M"    # Screen understanding
embeddings = "nomic-embed-text"     # Vector memory embeddings
cloud = "claude-sonnet-4-6"         # Anthropic cloud fallback

[routing]
prefer_local = true              # Use local models when possible
cloud_threshold = "complex"      # When to use cloud: complex | always | never
require_internet_for_cloud = true

[voice]
wake_words = ["hey nova", "nova"]
stt_model = "large-v3"           # Whisper model: tiny, base, small, medium, large-v3
tts_voice = "af_nova"            # Kokoro voice: af_nova, am_adam, etc.
tts_speed = 1.0                  # Speech speed multiplier
mic_device = "default"           # ALSA/PulseAudio device name

[screen]
capture_interval = 3             # Seconds between screen captures
enable_vision = true             # Enable LLaVA screen analysis
store_screenshots = false        # Privacy: don't persist raw screenshots

[privacy]
local_only = true                # Never send data to cloud by default
allowed_cloud_data = []          # Data types user consented to share
encrypt_context_store = true     # Encrypt SQLite and ChromaDB data
audit_all_actions = true         # Log every action to audit trail

[anthropic]
api_key = ""                     # Set via ANTHROPIC_API_KEY env var
model = "claude-sonnet-4-6"

[paths]
nova_home = "~/.nova"            # User data directory
models_dir = "/opt/nova/models"  # Ollama model storage
log_dir = "~/.nova/logs"         # Service log files
```

### Section: `[core]`

| Key | Default | Description |
|---|---|---|
| `port` | `8765` | Port for nova-core FastAPI service |
| `debug` | `false` | Enable FastAPI debug mode with auto-reload |
| `log_level` | `"INFO"` | Python logging level |

### Section: `[models]`

| Key | Default | Description |
|---|---|---|
| `primary` | `"nova-brain"` | Main conversational model (custom Ollama model) |
| `fast` | `"llama3.2:3b-instruct-q8_0"` | Quick-response model for simple commands |
| `code` | `"qwen2.5-coder:32b-instruct-q4_K_M"` | Code generation and debugging |
| `vision` | `"llava:34b-v1.6-q4_K_M"` | Screen understanding and image analysis |
| `embeddings` | `"nomic-embed-text"` | Text embeddings for vector memory |
| `cloud` | `"claude-sonnet-4-6"` | Cloud fallback for complex reasoning |

### Section: `[routing]`

| Key | Default | Description |
|---|---|---|
| `prefer_local` | `true` | Prefer local models even if cloud is available |
| `cloud_threshold` | `"complex"` | `"complex"` = only for complex reasoning; `"always"` = cloud-first; `"never"` = local only |
| `require_internet_for_cloud` | `true` | Verify internet before routing to cloud |

The model router uses keyword matching to select the appropriate tier:

| Keyword | Tier | Model |
|---|---|---|
| `code`, `debug`, `script` | `CODE` | Qwen2.5-Coder 32B |
| `analyze`, `research` | `CLOUD` | Claude Sonnet |
| `draft`, `summarize` | `LOCAL` | Llama 3.3 70B |
| `remind`, `open`, `close`, `volume` | `INSTANT` | Llama 3.2 3B |

### Section: `[voice]`

| Key | Default | Description |
|---|---|---|
| `wake_words` | `["hey nova", "nova"]` | Phrases to trigger voice activation |
| `stt_model` | `"large-v3"` | Whisper model size (larger = more accurate) |
| `tts_voice` | `"af_nova"` | Kokoro voice identifier |
| `tts_speed` | `1.0` | Speech speed (0.5 = half, 2.0 = double) |
| `mic_device` | `"default"` | Audio input device |

### Section: `[screen]`

| Key | Default | Description |
|---|---|---|
| `capture_interval` | `3` | Seconds between screen captures (lower = more context, higher = less CPU) |
| `enable_vision` | `true` | Enable LLaVA screen analysis |
| `store_screenshots` | `false` | If `false`, screenshots are analyzed and immediately deleted |

**Privacy Note:** Setting `store_screenshots = false` ensures raw screenshots are never persisted to disk. Only the LLaVA-generated text description is stored.

### Section: `[privacy]`

| Key | Default | Description |
|---|---|---|
| `local_only` | `true` | If `true`, no data is sent to cloud APIs without explicit consent |
| `allowed_cloud_data` | `[]` | List of data types the user has consented to share: `screen_content`, `file_content`, `clipboard`, `calendar`, `email`, `location` |
| `encrypt_context_store` | `true` | Encrypt SQLite world model and ChromaDB vector store with Fernet |
| `audit_all_actions` | `true` | Log every NOVA action to an immutable SQLite audit trail |

### Section: `[anthropic]`

| Key | Default | Description |
|---|---|---|
| `api_key` | `""` | Anthropic API key. Prefer setting via `ANTHROPIC_API_KEY` environment variable |
| `model` | `"claude-sonnet-4-6"` | Claude model name for cloud routing |

### Section: `[paths]`

| Key | Default | Description |
|---|---|---|
| `nova_home` | `"~/.nova"` | User data directory for SQLite, ChromaDB, logs, and preferences |
| `models_dir` | `"/opt/nova/models"` | Ollama model storage location |
| `log_dir` | `"~/.nova/logs"` | Service log output directory |

---

## Environment Variables

Environment variables override any value in `nova.toml`. Prefix with `NOVA_` and use uppercase with underscores.

| Variable | Maps To | Example |
|---|---|---|
| `NOVA_CORE_PORT` | `core.port` | `8765` |
| `NOVA_DEBUG` | `core.debug` | `true` |
| `NOVA_LOG_LEVEL` | `core.log_level` | `DEBUG` |
| `NOVA_OLLAMA_HOST` | `models.ollama_host` | `http://localhost:11434` |
| `NOVA_PORCUPINE_KEY` | `voice.porcupine_key` | `your-picovoice-key` |
| `ANTHROPIC_API_KEY` | `anthropic.api_key` | `sk-ant-...` |
| `NOVA_LOCAL_ONLY` | `privacy.local_only` | `true` |
| `NOVA_NOVA_HOME` | `paths.nova_home` | `/home/nova/.nova` |

```bash
# Run with debug mode and cloud enabled
NOVA_DEBUG=true NOVA_LOCAL_ONLY=false make dev
```

---

## Service-Specific Config

### Ollama Custom Model (`config/ollama/modelfile/nova-brain`)

```dockerfile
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
```

To create the custom model after editing:

```bash
ollama create nova-brain -f config/ollama/modelfile/nova-brain
```

### systemd Services

All services are managed by systemd. User-level services are preferred:

```bash
# Enable user-level services
systemctl --user enable nova-core nova-voice nova-screen nova-exec

# Start services
systemctl --user start nova-core

# Check status
systemctl --user status nova-core

# View logs
journalctl --user -u nova-core -f
```

---

## Privacy Settings

### Privacy Levels

NOVA OS supports three privacy presets:

#### Local Only (Default)

```toml
[privacy]
local_only = true
allowed_cloud_data = []
encrypt_context_store = true
audit_all_actions = true
```

- No data leaves the machine
- Cloud models are disabled
- All context is encrypted at rest
- Every action is logged

### Cloud Assisted

```toml
[privacy]
local_only = false
allowed_cloud_data = ["screen_content", "clipboard"]
encrypt_context_store = true
audit_all_actions = true
```

- Cloud models used for complex reasoning
- Only consented data types sent to cloud
- Screen and clipboard may be shared with Claude API
- Files and emails remain local

### Cloud First

```toml
[privacy]
local_only = false
allowed_cloud_data = ["screen_content", "file_content", "clipboard", "calendar", "email"]
encrypt_context_store = true
audit_all_actions = true
```

- Cloud models used for all tasks
- All context may be sent to Claude API
- Local models used as fallback

### Changing Privacy Settings

```bash
# Edit config
nano ~/.nova/nova.toml

# Restart core to apply
systemctl --user restart nova-core
```

---

## Model Configuration

### Adding Custom Models

Edit `nova.toml` to add or replace models:

```toml
[models]
primary = "custom-model-name"  # Must be pullable by Ollama or available via API
```

Then pull the model:

```bash
ollama pull your-custom-model
```

### Model Router Customization

The model router is defined in `nova-core/src/nova_core/intelligence/router.py`. You can add custom routing rules by editing the `ROUTING_RULES` dictionary:

```python
ROUTING_RULES = {
    "deploy": ModelTier.CODE,      # Route "deploy" to code model
    "write": ModelTier.LOCAL,      # Route "write" to local 70B
    # Add your keywords here
}
```

### GPU Memory Tuning

If you have less VRAM, reduce model sizes:

```toml
[models]
primary = "llama3.3:70b-instruct-q3_K_M"  # Lower quantization
fast = "llama3.2:3b-instruct-q4_0"        # Even smaller
vision = "llava:13b-v1.6-q4_K_M"          # Smaller vision model
```

---

## Hyprland Integration

NOVA OS uses Hyprland as its Wayland compositor. Keybindings are defined in `config/hyprland.conf`:

| Keybinding | Action |
|---|---|
| `Super + Space` | Open NOVA command palette |
| `Super + N` | Toggle ambient sidebar |
| `Super + Shift + S` | Screenshot + ask NOVA |
| `Super + V` | Toggle voice wake word (backup) |
| `Super + Return` | Open terminal (foot) |
| `Super + Q` | Close active window |
| `Super + F` | Toggle fullscreen |
| `Super + Tab` | Cycle to next window |

Window rules ensure NOVA UI elements behave correctly:

```ini
windowrulev2=float,class:nova-shell
windowrulev2=pin,class:nova-sidebar
windowrulev2=move 0 0,class:nova-sidebar
windowrulev2=size 380 100%,class:nova-sidebar
```

### Customizing Keybindings

Edit `~/.config/hypr/hyprland.conf` after installation:

```ini
# Example: Change command palette to Super + D
bind=SUPER,D,exec,nova-shell command-palette
```

Reload Hyprland config:

```bash
hyprctl reload
```

---

## Troubleshooting

### Ollama Connection Failed

```bash
# Check if Ollama is running
curl http://localhost:11434/api/tags

# Restart Ollama
sudo systemctl restart ollama

# Check logs
journalctl -u ollama -f
```

### GPU Out of Memory

```bash
# Reduce model size in nova.toml
[models]
primary = "llama3.3:70b-instruct-q3_K_M"

# Or reduce context window
# In Ollama modelfile: PARAMETER num_ctx 16384
```

### Voice Pipeline Not Responding

```bash
# Check microphone
cat /proc/asound/cards
arecord -l

# Restart voice service
systemctl --user restart nova-voice

# Check Porcupine key in config
# Required: voice.porcupine_key in nova.toml
```

### Screen Capture Not Working

```bash
# Check if grim is installed (Wayland)
which grim

# Or scrot (X11 fallback)
which scrot

# Check wl-clipboard
which wl-paste

# Test capture manually
grim /tmp/test.png
```

### Config Not Loading

```bash
# Check config path
ls ~/.nova/nova.toml

# Validate TOML syntax
python3 -c "import tomllib; print(tomllib.load(open('$HOME/.nova/nova.toml', 'rb')))"

# Check environment overrides
env | grep NOVA_
```

---

*For API details, see [API Reference](api.md). For contribution guidelines, see [Contributing](contributing.md).*
