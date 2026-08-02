# NOVA OS — AI-Native Operating System Build Guide
> Built on Ubuntu 26.04 LTS · Ryzen 5000 · 64 GB RAM · RTX 5080  
> Primary AI: Llama 3.3 70B (local) + Claude API (cloud fallback)  
> Author: Arrnaya (Arun Kumar Yadav)

---

## Table of Contents

---

1. [Vision and Philosophy](#1-vision-and-philosophy)
2. [Hardware Utilization Map](#2-hardware-utilization-map)
3. [Full System Architecture](#3-full-system-architecture)
4. [Repository Structure](#4-repository-structure)
5. [Phase 1 — Base OS Setup](#5-phase-1--base-os-setup)
6. [Phase 2 — AI Runtime Layer](#6-phase-2--ai-runtime-layer)
7. [Phase 3 — Voice Pipeline](#7-phase-3--voice-pipeline)
8. [Phase 4 — Intelligence Core](#8-phase-4--intelligence-core)
9. [Phase 5 — Context and Perception Engine](#9-phase-5--context-and-perception-engine)
10. [Phase 6 — Execution Layer](#10-phase-6--execution-layer)
11. [Phase 7 — World Model and Memory](#11-phase-7--world-model-and-memory)
12. [Phase 8 — Shell and UI Layer](#12-phase-8--shell-and-ui-layer)
13. [Phase 9 — Privacy and Security](#13-phase-9--privacy-and-security)
14. [Phase 10 — Packaging and Distribution](#14-phase-10--packaging-and-distribution)
15. [API Reference](#15-api-reference)
16. [Configuration Reference](#16-configuration-reference)
17. [Testing Strategy](#17-testing-strategy)
18. [Roadmap](#18-roadmap)

---

## 1. Vision and Philosophy

NOVA OS is not a chatbot bolted onto a Linux desktop. It is a fundamentally different computing paradigm where **intent replaces applications** as the primary abstraction. Instead of managing apps, windows, and files, the user states goals in natural language and the OS figures out how to achieve them.

### Core Design Principles

| Principle | What it means |
|---|---|
| **Intent over apps** | "Send John the report" not "open Mail, attach file, type address, click send" |
| **Local first** | 70B model runs entirely on GPU — no data leaves the machine by default |
| **Proactive not reactive** | OS surfaces relevant information before you ask |
| **Persistent memory** | Knows your history, preferences, relationships, projects across all sessions |
| **Transparent agency** | Every action the OS takes is logged and reversible |
| **Privacy by architecture** | Encrypted context store, explicit consent for any cloud processing |

### What Makes This Different from Copilot / Siri / Gemini

- Runs a frontier-class model **locally** on your GPU — zero cloud dependency for daily use
- Sees your **entire screen** in real time as persistent context
- Has **multi-agent task decomposition** — complex tasks get broken into parallel sub-tasks
- Builds a **world model** of your life over time — people, projects, deadlines, preferences
- Can **execute** across your entire system, not just answer questions
- Completely **open source** — you own everything, modify everything

---

## 2. Hardware Utilization Map

```
┌─────────────────────────────────────────────────────────────────┐
│                    YOUR HARDWARE                                  │
│                                                                   │
│  RTX 5080 (16 GB VRAM)          Ryzen 5000 (16 cores)           │
│  ├── Llama 3.3 70B Q4           ├── Agent orchestration (4c)    │
│  │   ~40 tokens/sec             ├── Context engine (2c)         │
│  ├── Whisper large-v3 STT       ├── File indexer (2c)           │
│  ├── Vision model (LLaVA)       ├── Voice pipeline (2c)         │
│  └── Embedding model            └── OS baseline (6c)            │
│                                                                   │
│  64 GB RAM                                                        │
│  ├── Llama 3.3 70B Q4: ~38 GB (in VRAM, offloaded layers here)  │
│  ├── ChromaDB vector store: ~2 GB                                │
│  ├── SQLite world model: ~1 GB                                   │
│  ├── Screen context buffer: ~500 MB                              │
│  └── OS + apps: ~8 GB free                                       │
└─────────────────────────────────────────────────────────────────┘
```

### Model Selection by Task

| Task | Model | Location | Latency |
|---|---|---|---|
| Conversational AI | Llama 3.3 70B Q4_K_M | GPU | ~40 tok/s |
| Instant responses | Llama 3.2 3B Q8 | GPU | <100ms |
| Code generation | Qwen2.5-Coder 32B Q4 | GPU | ~25 tok/s |
| Screen understanding | LLaVA 1.6 34B | GPU | ~2s/frame |
| Embeddings | nomic-embed-text | GPU | <50ms |
| Complex reasoning | Claude claude-sonnet-4-6 API | Cloud | ~2-5s |
| Speech to text | Whisper large-v3 | GPU | ~0.3x realtime |
| Text to speech | Kokoro 82M | CPU | ~50ms/sentence |

---

## 3. Full System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         USER INTENT LAYER                           │
│   Voice ──── Text ──── Gesture ──── Hotkey ──── Ambient trigger    │
└─────────────────────┬───────────────────────────────────────────────┘
                       │
┌─────────────────────▼───────────────────────────────────────────────┐
│                    NOVA INTELLIGENCE CORE                           │
│   nova-core (Python FastAPI service, always running)                │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐             │
│  │  Intent      │  │  Task        │  │  Agent       │             │
│  │  Parser      │──│  Planner     │──│  Router      │             │
│  │  (LangChain) │  │  (LangGraph) │  │              │             │
│  └──────────────┘  └──────────────┘  └──────┬───────┘             │
│                                              │                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────▼───────┐             │
│  │  World       │  │  Context     │  │  Safety      │             │
│  │  Model DB    │◄─│  Engine      │  │  Layer       │             │
│  │  (ChromaDB)  │  │  (screen,    │  │  (confirm    │             │
│  │              │  │   files,     │  │   risky ops) │             │
│  └──────────────┘  │   calendar)  │  └──────────────┘             │
│                    └──────────────┘                                 │
└─────────────────────┬───────────────────────────────────────────────┘
                       │
          ┌────────────┼────────────┐
          │            │            │
┌─────────▼──┐  ┌──────▼─────┐  ┌──▼──────────┐
│  LOCAL AI  │  │ CLOUD AI   │  │  EXECUTION  │
│  Ollama    │  │ Claude API │  │  SERVICES   │
│  +models   │  │            │  │             │
└────────────┘  └────────────┘  │  xdotool    │
                                 │  AT-SPI     │
                                 │  Playwright │
                                 │  subprocess │
                                 │  email API  │
                                 └─────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────┐
│                         SHELL AND UI LAYER                          │
│   Hyprland compositor + nova-shell (GTK4/Python or Tauri/Rust)     │
│                                                                     │
│   ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐  │
│   │ Command    │  │ Ambient    │  │  Activity  │  │  Workspace │  │
│   │ Palette    │  │ Sidebar    │  │  Feed      │  │  Manager   │  │
│   └────────────┘  └────────────┘  └────────────┘  └────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────┐
│                    UBUNTU 24.04 LTS (MINIMAL)                       │
│        Linux kernel 7.0 · Wayland · PipeWire · systemd             │
└─────────────────────────────────────────────────────────────────────┘
```

### Service Communication Map

```
nova-voice  ──(WebSocket)──►  nova-core
nova-screen ──(HTTP POST)──►  nova-core
nova-shell  ──(HTTP/IPC)───►  nova-core
nova-core   ──(HTTP)───────►  ollama:11434
nova-core   ──(HTTPS)──────►  api.anthropic.com
nova-core   ──(SQLite)─────►  ~/.nova/world.db
nova-core   ──(ChromaDB)───►  ~/.nova/vectors/
nova-exec   ──(subprocess)─►  OS tools (xdotool, etc.)
```

---

## 4. Repository Structure

```
nova-os/
├── README.md
├── ARCHITECTURE.md          # This file
├── install.sh               # One-command installer
├── Makefile                 # Dev shortcuts
│
├── nova-core/               # Intelligence core service
│   ├── pyproject.toml
│   ├── src/
│   │   └── nova_core/
│   │       ├── __init__.py
│   │       ├── main.py          # FastAPI app entrypoint
│   │       ├── config.py        # Settings (pydantic-settings)
│   │       ├── router/
│   │       │   ├── intent.py    # POST /intent
│   │       │   ├── context.py   # GET /context
│   │       │   └── memory.py    # GET/POST /memory
│   │       ├── intelligence/
│   │       │   ├── planner.py   # LangGraph task planner
│   │       │   ├── agents.py    # Agent definitions
│   │       │   ├── router.py    # Local vs cloud routing
│   │       │   └── safety.py    # Action confirmation
│   │       ├── memory/
│   │       │   ├── world_model.py    # SQLite operations
│   │       │   ├── vector_store.py   # ChromaDB operations
│   │       │   └── embedder.py       # nomic-embed-text
│   │       ├── context/
│   │       │   ├── screen.py         # Screenshot + vision
│   │       │   ├── files.py          # File system watcher
│   │       │   ├── calendar.py       # Calendar integration
│   │       │   └── clipboard.py      # Clipboard monitor
│   │       └── models/
│   │           ├── ollama.py         # Local LLM client
│   │           └── claude.py         # Anthropic API client
│   └── tests/
│
├── nova-voice/              # Voice pipeline service
│   ├── pyproject.toml
│   └── src/
│       └── nova_voice/
│           ├── main.py          # WebSocket server
│           ├── wake_word.py     # Porcupine wake word
│           ├── stt.py           # Whisper STT
│           └── tts.py           # Kokoro TTS
│
├── nova-screen/             # Screen perception service
│   ├── pyproject.toml
│   └── src/
│       └── nova_screen/
│           ├── main.py          # Screenshot daemon
│           ├── capture.py       # Screen capture (scrot/grim)
│           └── vision.py        # LLaVA vision analysis
│
├── nova-exec/               # Execution service
│   ├── pyproject.toml
│   └── src/
│       └── nova_exec/
│           ├── main.py
│           ├── computer.py      # xdotool + AT-SPI
│           ├── browser.py       # Playwright
│           ├── filesystem.py    # File operations
│           ├── code.py          # Sandboxed execution
│           └── comms.py         # Email / messaging
│
├── nova-shell/              # UI layer
│   ├── src/                 # Python GTK4 or Tauri/Rust
│   │   ├── main.py
│   │   ├── command_palette.py
│   │   ├── ambient_sidebar.py
│   │   ├── activity_feed.py
│   │   └── workspace_manager.py
│   └── assets/
│       ├── icons/
│       └── themes/
│
├── config/
│   ├── nova.toml            # Main config file
│   ├── hyprland.conf        # Hyprland WM config
│   ├── systemd/             # Service unit files
│   │   ├── nova-core.service
│   │   ├── nova-voice.service
│   │   ├── nova-screen.service
│   │   └── nova-exec.service
│   └── ollama/
│       └── modelfile/       # Custom model configs
│
├── scripts/
│   ├── install-base.sh      # Ubuntu base setup
│   ├── install-nvidia.sh    # NVIDIA + CUDA setup
│   ├── install-ollama.sh    # Ollama + model pulls
│   ├── install-hyprland.sh  # Wayland + Hyprland
│   └── setup-nova.sh        # nova services setup
│
└── docs/
    ├── api.md
    ├── configuration.md
    └── contributing.md
```

---

## 5. Phase 1 — Base OS Setup

### 5.1 Ubuntu Minimal Install

Download Ubuntu 26.04 LTS Server ISO (not Desktop — we build our own UI layer).

**During install, select only:**
- OpenSSH Server
- Nothing else

```bash
# After first boot — run as your user
sudo apt update && sudo apt upgrade -y

# Install essential build tools
sudo apt install -y \
  build-essential git curl wget \
  python3.12 python3.12-venv python3-pip \
  pipx uv \
  cmake pkg-config \
  libssl-dev libffi-dev \
  alsa-utils pipewire pipewire-alsa pipewire-pulse \
  portaudio19-dev \
  libgtk-4-dev libadwaita-1-dev \
  xdotool at-spi2-core \
  scrot grim slurp \
  jq unzip

# Install pipx and uv for Python tooling
pipx ensurepath
pip install uv
```

Download Ubuntu 26.04 LTS Server ISO (not Desktop — we build our own UI layer).

**During install, select only:**
- OpenSSH Server
- Nothing else

```bash
# After first boot — run as your user
sudo apt update && sudo apt upgrade -y

# Install essential build tools
sudo apt install -y \
  build-essential git curl wget \
  python3.12 python3.12-venv python3-pip \
  pipx uv \
  cmake pkg-config \
  libssl-dev libffi-dev \
  alsa-utils pipewire pipewire-alsa pipewire-pulse \
  portaudio19-dev \
  libgtk-4-dev libadwaita-1-dev \
  xdotool at-spi2-core \
  scrot grim slurp \
  jq unzip

# Install pipx and uv for Python tooling
pipx ensurepath
pip install uv
```

### 5.2 NVIDIA Drivers + CUDA

```bash
# Add NVIDIA repository
wget https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2604/x86_64/cuda-keyring_1.1-1_amd64.deb
sudo dpkg -i cuda-keyring_1.1-1_amd64.deb
sudo apt update

# Install driver + CUDA toolkit
sudo apt install -y \
  nvidia-driver-570 \
  cuda-toolkit-12-4 \
  libcudnn9-cuda-12

# Reboot required
sudo reboot

# Verify after reboot
nvidia-smi
nvcc --version
```

**Expected output from `nvidia-smi`:**
```
+-----------------------------------------------------------------------------+
| NVIDIA-SMI 570.xx   Driver Version: 570.xx   CUDA Version: 12.4           |
| GPU  Name         Temp  Perf  Pwr:Usage/Cap |  Memory-Usage  | GPU-Util   |
|  0  RTX 5080       35C   P8   20W / 320W    |    0MiB/16376MiB|   0%      |
+-----------------------------------------------------------------------------+
```

### 5.3 Wayland + Hyprland

```bash
# Add Hyprland PPA
sudo add-apt-repository ppa:hyprland-development-community/hyprland-git
sudo apt update
sudo apt install -y hyprland hyprpaper hyprlock hypridle waybar rofi-wayland

# Display manager (lightweight)
sudo apt install -y greetd
sudo systemctl enable greetd

# Configure greetd to launch Hyprland
sudo tee /etc/greetd/config.toml << 'EOF'
[terminal]
vt = 1

[default_session]
command = "Hyprland"
user = "nova"
EOF
```

### 5.4 Audio (PipeWire)

```bash
# PipeWire audio stack
sudo apt install -y \
  pipewire pipewire-alsa pipewire-pulse \
  wireplumber \
  pavucontrol

# Enable for current user
systemctl --user enable --now pipewire pipewire-pulse wireplumber

# Test microphone
arecord -l   # list recording devices
aplay -l     # list playback devices
```

---

## 6. Phase 2 — AI Runtime Layer

### 6.1 Ollama Installation

```bash
# Install Ollama
curl -fsSL https://ollama.com/install.sh | sh

# Configure for GPU
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf << 'EOF'
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_MODELS=/opt/nova/models"
Environment="CUDA_VISIBLE_DEVICES=0"
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ollama

# Verify
curl http://localhost:11434/api/tags
```
sudo add-apt-repository ppa:hyprland-development-community/hyprland-git
sudo apt update
sudo apt install -y hyprland hyprpaper hyprlock hypridle waybar rofi-wayland

# Display manager (lightweight)
sudo apt install -y greetd
sudo systemctl enable greetd

# Configure greetd to launch Hyprland
sudo tee /etc/greetd/config.toml << 'EOF'
[terminal]
vt = 1

[default_session]
command = "Hyprland"
user = "nova"
EOF
```

### 5.4 Audio (PipeWire)

```bash
# PipeWire audio stack
sudo apt install -y \
  pipewire pipewire-alsa pipewire-pulse \
  wireplumber \
  pavucontrol

# Enable for current user
systemctl --user enable --now pipewire pipewire-pulse wireplumber

# Test microphone
arecord -l   # list recording devices
aplay -l     # list playback devices
```

---

## 6. Phase 2 — AI Runtime Layer

### 6.1 Ollama Installation

```bash
# Install Ollama
curl -fsSL https://ollama.com/install.sh | sh

# Configure for GPU
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf << 'EOF'
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_MODELS=/opt/nova/models"
Environment="CUDA_VISIBLE_DEVICES=0"
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ollama

# Verify
curl http://localhost:11434/api/tags
```

### 6.2 Model Downloads

```bash
# Pull all required models (will take ~2 hours depending on internet speed)

# Primary brain — 70B, best quality
ollama pull llama3.3:70b-instruct-q4_K_M

# Fast model — 3B, instant responses  
ollama pull llama3.2:3b-instruct-q8_0

# Code specialist
ollama pull qwen2.5-coder:32b-instruct-q4_K_M

# Vision model — understands screen content
ollama pull llava:34b-v1.6-q4_K_M

# Embeddings — for vector memory
ollama pull nomic-embed-text:latest

# Verify all pulled
ollama list
```

### 6.3 Custom Modelfiles

```bash
# Create NOVA system prompt for primary model
mkdir -p /opt/nova/models/modelfiles

cat > /opt/nova/models/modelfiles/nova-brain << 'EOF'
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
ollama create nova-brain -f /opt/nova/models/modelfiles/nova-brain
```

### 6.4 Intelligent Model Router

The router decides which model to use based on task complexity and whether internet is available.

```python
# nova-core/src/nova_core/intelligence/router.py

from enum import Enum
from dataclasses import dataclass
from typing import Optional
import httpx

class ModelTier(Enum):
    INSTANT = "instant"       # Llama 3.2 3B — <100ms, simple tasks
    LOCAL = "local"           # Llama 3.3 70B — best local quality
    CODE = "code"             # Qwen2.5-Coder — code tasks
    VISION = "vision"         # LLaVA — screen understanding
    CLOUD = "cloud"           # Claude API — complex reasoning

@dataclass
class RoutingDecision:
    tier: ModelTier
    model: str
    reasoning: str
    estimated_latency_ms: int

class ModelRouter:
    """Routes tasks to the appropriate model based on complexity and type."""
    
    ROUTING_RULES = {
        # Task keywords → tier
        "code": ModelTier.CODE,
        "debug": ModelTier.CODE,
        "script": ModelTier.CODE,
        "analyze": ModelTier.CLOUD,
        "research": ModelTier.CLOUD,
        "draft": ModelTier.LOCAL,
        "summarize": ModelTier.LOCAL,
        "remind": ModelTier.INSTANT,
        "open": ModelTier.INSTANT,
        "close": ModelTier.INSTANT,
        "volume": ModelTier.INSTANT,
    }
    
    MODEL_MAP = {
        ModelTier.INSTANT: "llama3.2:3b-instruct-q8_0",
        ModelTier.LOCAL: "nova-brain",
        ModelTier.CODE: "qwen2.5-coder:32b-instruct-q4_K_M",
        ModelTier.VISION: "llava:34b-v1.6-q4_K_M",
        ModelTier.CLOUD: "claude-sonnet-4-6",
    }
    
    def route(self, intent: str, has_internet: bool = True) -> RoutingDecision:
        intent_lower = intent.lower()
        
        # Check keyword rules
        for keyword, tier in self.ROUTING_RULES.items():
            if keyword in intent_lower:
                if tier == ModelTier.CLOUD and not has_internet:
                    tier = ModelTier.LOCAL  # Fallback to local
                return RoutingDecision(
                    tier=tier,
                    model=self.MODEL_MAP[tier],
                    reasoning=f"Keyword match: '{keyword}'",
                    estimated_latency_ms=self._estimate_latency(tier)
                )
        
        # Default to local 70B
        return RoutingDecision(
            tier=ModelTier.LOCAL,
            model=self.MODEL_MAP[ModelTier.LOCAL],
            reasoning="Default routing",
            estimated_latency_ms=self._estimate_latency(ModelTier.LOCAL)
        )
    
    def _estimate_latency(self, tier: ModelTier) -> int:
        latency_map = {
            ModelTier.INSTANT: 100,
            ModelTier.LOCAL: 800,
            ModelTier.CODE: 1200,
            ModelTier.VISION: 2000,
            ModelTier.CLOUD: 3000,
        }
        return latency_map[tier]
```

---

## 7. Phase 3 — Voice Pipeline

### 7.1 Service Setup

```bash
# Install Python dependencies for nova-voice
cd nova-os/nova-voice
uv init
uv add \
  faster-whisper \
  pvporcupine \
  pyaudio \
  websockets \
  numpy \
  kokoro-onnx \
  sounddevice \
  scipy
```

### 7.2 Wake Word Detection

```python
# nova-voice/src/nova_voice/wake_word.py

import pvporcupine
import pyaudio
import struct
import asyncio
from pathlib import Path

class WakeWordDetector:
    """Always-on wake word detection using Picovoice Porcupine."""
    
    WAKE_WORDS = ["hey nova", "nova"]
    
    def __init__(self, access_key: str):
        self.porcupine = pvporcupine.create(
            access_key=access_key,
            keywords=self.WAKE_WORDS
        )
        self.audio = pyaudio.PyAudio()
        self.stream = None
        
    def start(self) -> None:
        self.stream = self.audio.open(
            rate=self.porcupine.sample_rate,
            channels=1,
            format=pyaudio.paInt16,
            input=True,
            frames_per_buffer=self.porcupine.frame_length
        )
    
    def listen(self) -> int:
        """Blocking call — returns index of detected keyword or -1."""
        if not self.stream:
            self.start()
        
        pcm = self.stream.read(self.porcupine.frame_length)
        pcm_unpacked = struct.unpack_from("h" * self.porcupine.frame_length, pcm)
        return self.porcupine.process(pcm_unpacked)
    
    def cleanup(self):
        if self.stream:
            self.stream.close()
        self.audio.terminate()
        self.porcupine.delete()
```

### 7.3 Speech-to-Text (Whisper)

```python
# nova-voice/src/nova_voice/stt.py

from faster_whisper import WhisperModel
import pyaudio
import numpy as np
import wave
import tempfile
from pathlib import Path

class SpeechToText:
    """Local Whisper STT — runs on GPU via CUDA."""
    
    SILENCE_THRESHOLD = 500
    SILENCE_DURATION = 1.5   # seconds of silence = end of utterance
    SAMPLE_RATE = 16000
    
    def __init__(self):
        # large-v3 for accuracy; change to 'medium' for speed
        self.model = WhisperModel(
            "large-v3",
            device="cuda",
            compute_type="float16"
        )
        self.audio = pyaudio.PyAudio()
    
    def record_utterance(self) -> np.ndarray:
        """Record audio until silence detected. Returns numpy array."""
        stream = self.audio.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=self.SAMPLE_RATE,
            input=True,
            frames_per_buffer=1024
        )
        
        frames = []
        silent_chunks = 0
        silence_limit = int(self.SILENCE_DURATION * self.SAMPLE_RATE / 1024)
        
        while True:
            data = stream.read(1024)
            frames.append(data)
            
            # Check for silence
            audio_data = np.frombuffer(data, dtype=np.int16)
            if np.abs(audio_data).mean() < self.SILENCE_THRESHOLD:
                silent_chunks += 1
            else:
                silent_chunks = 0
            
            if silent_chunks > silence_limit and len(frames) > 20:
                break
        
        stream.close()
        
        audio_array = np.frombuffer(b"".join(frames), dtype=np.int16)
        return audio_array.astype(np.float32) / 32768.0
    
    def transcribe(self, audio: np.ndarray) -> str:
        """Transcribe audio to text."""
        segments, _ = self.model.transcribe(
            audio,
            language="en",
            beam_size=5,
            vad_filter=True
        )
        return " ".join(s.text.strip() for s in segments)
```

### 7.4 Text-to-Speech (Kokoro)

```python
# nova-voice/src/nova_voice/tts.py

from kokoro_onnx import Kokoro
import sounddevice as sd
import numpy as np

class TextToSpeech:
    """Kokoro 82M — fast, natural sounding, runs on CPU."""
    
    SAMPLE_RATE = 24000
    VOICE = "af_nova"  # American female, natural tone
    
    def __init__(self):
        self.kokoro = Kokoro("kokoro-v0_19.onnx", "voices.bin")
    
    def speak(self, text: str, speed: float = 1.0) -> None:
        """Convert text to speech and play immediately."""
        samples, _ = self.kokoro.create(
            text,
            voice=self.VOICE,
            speed=speed,
            lang="en-us"
        )
        sd.play(samples, self.SAMPLE_RATE, blocking=True)
    
    async def speak_async(self, text: str) -> None:
        """Non-blocking version for use in async contexts."""
        import asyncio
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self.speak, text)
```

### 7.5 Voice Pipeline Main Loop

```python
# nova-voice/src/nova_voice/main.py

import asyncio
import websockets
import json
from .wake_word import WakeWordDetector
from .stt import SpeechToText
from .tts import TextToSpeech
from nova_core.config import settings

class VoicePipeline:
    """Main voice pipeline — wake word → STT → core → TTS."""
    
    def __init__(self):
        self.wake_word = WakeWordDetector(settings.porcupine_key)
        self.stt = SpeechToText()
        self.tts = TextToSpeech()
        self.core_ws_url = f"ws://localhost:{settings.core_port}/ws/voice"
    
    async def run(self):
        print("[NOVA Voice] Listening for wake word...")
        
        async with websockets.connect(self.core_ws_url) as ws:
            while True:
                # Blocking wait for wake word
                keyword_idx = await asyncio.get_event_loop().run_in_executor(
                    None, self.wake_word.listen
                )
                
                if keyword_idx >= 0:
                    # Play acknowledgment tone
                    self.tts.speak("Yes?")
                    
                    # Record utterance
                    audio = await asyncio.get_event_loop().run_in_executor(
                        None, self.stt.record_utterance
                    )
                    
                    # Transcribe
                    text = await asyncio.get_event_loop().run_in_executor(
                        None, self.stt.transcribe, audio
                    )
                    
                    if text.strip():
                        print(f"[NOVA Voice] Heard: {text}")
                        
                        # Send to core
                        await ws.send(json.dumps({
                            "type": "voice_intent",
                            "text": text,
                            "source": "voice"
                        }))
                        
                        # Receive response
                        response = await ws.recv()
                        data = json.loads(response)
                        
                        # Speak response
                        if data.get("speak"):
                            await self.tts.speak_async(data["speak"])

if __name__ == "__main__":
    pipeline = VoicePipeline()
    asyncio.run(pipeline.run())
```

---

## 8. Phase 4 — Intelligence Core

### 8.1 FastAPI Service

```python
# nova-core/src/nova_core/main.py

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import asyncio
import json

from .intelligence.planner import TaskPlanner
from .intelligence.router import ModelRouter
from .memory.world_model import WorldModel
from .context.screen import ScreenContext
from .config import settings

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    app.state.planner = TaskPlanner()
    app.state.router = ModelRouter()
    app.state.world_model = WorldModel()
    app.state.screen_context = ScreenContext()
    
    # Start background context collection
    asyncio.create_task(app.state.screen_context.run_loop())
    
    yield
    
    # Shutdown
    app.state.screen_context.stop()

app = FastAPI(title="NOVA Core", lifespan=lifespan)

app.add_middleware(CORSMiddleware, allow_origins=["*"])

@app.post("/intent")
async def handle_intent(request: dict):
    """Main intent endpoint — receives text, returns actions + response."""
    text = request.get("text", "")
    source = request.get("source", "text")  # text | voice | shell
    
    # Build context package
    context = {
        "screen": app.state.screen_context.latest_description,
        "clipboard": app.state.screen_context.clipboard_content,
        "memory": await app.state.world_model.relevant_memories(text),
        "recent_files": await app.state.world_model.recent_files(),
    }
    
    # Plan and execute
    result = await app.state.planner.execute(text, context)
    
    # Store interaction in world model
    await app.state.world_model.record_interaction(text, result)
    
    return result

@app.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket):
    """WebSocket endpoint for real-time voice communication."""
    await websocket.accept()
    
    try:
        while True:
            data = json.loads(await websocket.receive_text())
            
            if data["type"] == "voice_intent":
                result = await handle_intent(data)
                await websocket.send_text(json.dumps({
                    "speak": result.get("voice_response"),
                    "actions": result.get("actions", []),
                    "display": result.get("display_content")
                }))
    except WebSocketDisconnect:
        pass

@app.get("/context")
async def get_context():
    """Returns current OS context snapshot."""
    return {
        "screen": app.state.screen_context.latest_description,
        "clipboard": app.state.screen_context.clipboard_content,
        "active_window": app.state.screen_context.active_window,
        "recent_files": await app.state.world_model.recent_files(limit=10),
    }

@app.get("/health")
async def health():
    return {"status": "ok", "models_loaded": True}
```

### 8.2 LangGraph Task Planner

```python
# nova-core/src/nova_core/intelligence/planner.py

from langgraph.graph import StateGraph, END
from langchain_core.messages import HumanMessage, SystemMessage
from typing import TypedDict, Annotated, List
import operator
import json

from .agents import (
    FileAgent, BrowserAgent, AppControlAgent,
    EmailAgent, CodeAgent, SearchAgent
)
from .safety import SafetyLayer

class PlannerState(TypedDict):
    intent: str
    context: dict
    plan: List[dict]
    results: Annotated[List[dict], operator.add]
    final_response: str
    needs_confirmation: bool
    confirmation_message: str

class TaskPlanner:
    """LangGraph-based multi-step task planner."""
    
    AVAILABLE_AGENTS = {
        "file": FileAgent,
        "browser": BrowserAgent,
        "app_control": AppControlAgent,
        "email": EmailAgent,
        "code": CodeAgent,
        "search": SearchAgent,
    }
    
    def __init__(self):
        self.safety = SafetyLayer()
        self.graph = self._build_graph()
    
    def _build_graph(self) -> StateGraph:
        workflow = StateGraph(PlannerState)
        
        workflow.add_node("parse_intent", self._parse_intent)
        workflow.add_node("create_plan", self._create_plan)
        workflow.add_node("safety_check", self._safety_check)
        workflow.add_node("execute_step", self._execute_step)
        workflow.add_node("synthesize_response", self._synthesize_response)
        
        workflow.set_entry_point("parse_intent")
        workflow.add_edge("parse_intent", "create_plan")
        workflow.add_edge("create_plan", "safety_check")
        workflow.add_conditional_edges(
            "safety_check",
            lambda s: "needs_confirmation" if s["needs_confirmation"] else "execute",
            {
                "needs_confirmation": END,
                "execute": "execute_step"
            }
        )
        workflow.add_edge("execute_step", "synthesize_response")
        workflow.add_edge("synthesize_response", END)
        
        return workflow.compile()
    
    async def execute(self, intent: str, context: dict) -> dict:
        initial_state = PlannerState(
            intent=intent,
            context=context,
            plan=[],
            results=[],
            final_response="",
            needs_confirmation=False,
            confirmation_message=""
        )
        
        result = await self.graph.ainvoke(initial_state)
        return {
            "response": result["final_response"],
            "voice_response": self._to_voice(result["final_response"]),
            "actions": result["results"],
            "needs_confirmation": result["needs_confirmation"],
            "confirmation_message": result.get("confirmation_message")
        }
    
    def _to_voice(self, text: str) -> str:
        """Trim response to voice-appropriate length (1-3 sentences)."""
        sentences = text.split(". ")
        return ". ".join(sentences[:3]) + ("." if len(sentences) > 1 else "")
    
    async def _parse_intent(self, state: PlannerState) -> PlannerState:
        # Parse intent to understand what type of task this is
        # Returns structured intent classification
        pass
    
    async def _create_plan(self, state: PlannerState) -> PlannerState:
        # Break intent into executable steps using the LLM
        pass
    
    async def _safety_check(self, state: PlannerState) -> PlannerState:
        # Check if any planned actions are irreversible
        risky = self.safety.check_plan(state["plan"])
        if risky:
            state["needs_confirmation"] = True
            state["confirmation_message"] = self.safety.describe_risk(risky)
        return state
    
    async def _execute_step(self, state: PlannerState) -> PlannerState:
        # Execute each step in the plan using appropriate agents
        for step in state["plan"]:
            agent_type = step.get("agent")
            if agent_type in self.AVAILABLE_AGENTS:
                agent = self.AVAILABLE_AGENTS[agent_type]()
                result = await agent.execute(step)
                state["results"].append(result)
        return state
    
    async def _synthesize_response(self, state: PlannerState) -> PlannerState:
        # Synthesize all results into a final user-facing response
        pass
```

---

## 9. Phase 5 — Context and Perception Engine

### 9.1 Screen Context

```python
# nova-core/src/nova_core/context/screen.py

import asyncio
import subprocess
import base64
from pathlib import Path
import httpx
import time

class ScreenContext:
    """Captures and understands screen content in real time."""
    
    CAPTURE_INTERVAL = 3.0   # seconds between captures
    VISION_MODEL = "llava:34b-v1.6-q4_K_M"
    
    def __init__(self):
        self.latest_description = ""
        self.active_window = ""
        self.clipboard_content = ""
        self._running = False
    
    async def run_loop(self):
        """Background loop — capture and analyze screen continuously."""
        self._running = True
        
        while self._running:
            try:
                screenshot_path = await self._capture_screen()
                self.active_window = await self._get_active_window()
                self.clipboard_content = await self._get_clipboard()
                self.latest_description = await self._describe_screen(screenshot_path)
                
                # Cleanup temp file
                Path(screenshot_path).unlink(missing_ok=True)
                
            except Exception as e:
                print(f"[Screen] Error: {e}")
            
            await asyncio.sleep(self.CAPTURE_INTERVAL)
    
    async def _capture_screen(self) -> str:
        """Capture screen using grim (Wayland) or scrot (X11)."""
        path = f"/tmp/nova_screen_{int(time.time())}.png"
        
        # Try Wayland first, fall back to X11
        try:
            proc = await asyncio.create_subprocess_exec(
                "grim", path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            await proc.communicate()
        except FileNotFoundError:
            proc = await asyncio.create_subprocess_exec(
                "scrot", path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            await proc.communicate()
        
        return path
    
    async def _describe_screen(self, image_path: str) -> str:
        """Use LLaVA vision model to describe screen content."""
        with open(image_path, "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode()
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:11434/api/generate",
                json={
                    "model": self.VISION_MODEL,
                    "prompt": (
                        "Describe what is on this computer screen in 2-3 sentences. "
                        "Focus on: what application is open, what content is visible, "
                        "what the user appears to be doing. Be specific and factual."
                    ),
                    "images": [image_b64],
                    "stream": False
                }
            )
            data = response.json()
            return data.get("response", "")
    
    async def _get_active_window(self) -> str:
        """Get the title of the currently focused window."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "xdotool", "getactivewindow", "getwindowname",
                stdout=asyncio.subprocess.PIPE
            )
            stdout, _ = await proc.communicate()
            return stdout.decode().strip()
        except Exception:
            return ""
    
    async def _get_clipboard(self) -> str:
        """Get current clipboard content."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "wl-paste",  # Wayland
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, _ = await proc.communicate()
            return stdout.decode().strip()[:2000]  # Limit size
        except Exception:
            return ""
    
    def stop(self):
        self._running = False
```

### 9.2 File System Watcher

```python
# nova-core/src/nova_core/context/files.py

from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import asyncio
from pathlib import Path
from datetime import datetime
from typing import List, Dict

class FileActivityTracker(FileSystemEventHandler):
    """Tracks file system activity to build user context."""
    
    WATCH_PATHS = [
        Path.home() / "Documents",
        Path.home() / "Downloads",
        Path.home() / "Desktop",
        Path.home() / "Projects",
    ]
    
    IGNORE_EXTENSIONS = {".tmp", ".lock", ".swp", "~"}
    
    def __init__(self, callback):
        self.callback = callback  # async callable
        self.recent_files: List[Dict] = []
        self.observer = Observer()
    
    def start(self):
        for path in self.WATCH_PATHS:
            if path.exists():
                self.observer.schedule(self, str(path), recursive=True)
        self.observer.start()
    
    def stop(self):
        self.observer.stop()
        self.observer.join()
    
    def on_modified(self, event):
        if not event.is_directory:
            self._track_file(event.src_path, "modified")
    
    def on_created(self, event):
        if not event.is_directory:
            self._track_file(event.src_path, "created")
    
    def on_opened(self, event):
        if not event.is_directory:
            self._track_file(event.src_path, "opened")
    
    def _track_file(self, path: str, action: str):
        p = Path(path)
        if p.suffix in self.IGNORE_EXTENSIONS:
            return
        
        entry = {
            "path": str(p),
            "name": p.name,
            "action": action,
            "timestamp": datetime.now().isoformat(),
            "extension": p.suffix
        }
        
        self.recent_files.insert(0, entry)
        self.recent_files = self.recent_files[:100]  # Keep last 100
```

---

## 10. Phase 6 — Execution Layer

### 10.1 Computer Control

```python
# nova-exec/src/nova_exec/computer.py

import subprocess
import asyncio
from typing import Optional

class ComputerController:
    """Controls the computer using xdotool and AT-SPI accessibility."""
    
    async def click(self, x: int, y: int, button: int = 1) -> bool:
        """Click at screen coordinates."""
        result = await self._run(["xdotool", "mousemove", str(x), str(y), "click", str(button)])
        return result.returncode == 0
    
    async def type_text(self, text: str, delay: int = 12) -> bool:
        """Type text with realistic keystroke delay."""
        result = await self._run([
            "xdotool", "type",
            f"--delay={delay}",
            "--clearmodifiers",
            text
        ])
        return result.returncode == 0
    
    async def key_combo(self, combo: str) -> bool:
        """Press a key combination (e.g. 'ctrl+c', 'alt+Tab')."""
        result = await self._run(["xdotool", "key", combo])
        return result.returncode == 0
    
    async def focus_window(self, window_name: str) -> bool:
        """Focus a window by name."""
        result = await self._run([
            "xdotool", "search", "--name", window_name,
            "windowfocus", "--sync"
        ])
        return result.returncode == 0
    
    async def open_application(self, app_name: str) -> bool:
        """Open an application."""
        result = await self._run([app_name], detach=True)
        return True  # Fire and forget
    
    async def take_screenshot_region(
        self, x: int, y: int, w: int, h: int, output: str
    ) -> bool:
        """Capture a specific region of the screen."""
        result = await self._run([
            "grim", "-g", f"{x},{y} {w}x{h}", output
        ])
        return result.returncode == 0
    
    async def _run(self, cmd: list, detach: bool = False) -> subprocess.CompletedProcess:
        if detach:
            subprocess.Popen(cmd, start_new_session=True)
            return subprocess.CompletedProcess(cmd, 0)
        
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        return subprocess.CompletedProcess(
            cmd, proc.returncode,
            stdout.decode(), stderr.decode()
        )
```

### 10.2 Browser Agent (Playwright)

```python
# nova-exec/src/nova_exec/browser.py

from playwright.async_api import async_playwright, Browser, Page
from typing import Optional, Dict, Any

class BrowserAgent:
    """Playwright-based browser automation agent."""
    
    def __init__(self):
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
    
    async def start(self):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=False,  # Visible browser — user can see what's happening
            args=["--no-sandbox"]
        )
        self.page = await self.browser.new_page()
    
    async def navigate(self, url: str) -> str:
        """Navigate to URL and return page content."""
        await self.page.goto(url, wait_until="networkidle")
        return await self.page.content()
    
    async def search(self, query: str) -> list[Dict]:
        """Search DuckDuckGo and return top results."""
        await self.page.goto(f"https://duckduckgo.com/?q={query}")
        await self.page.wait_for_selector(".result")
        
        results = await self.page.evaluate("""
            () => Array.from(document.querySelectorAll('.result')).slice(0, 5).map(r => ({
                title: r.querySelector('.result__title')?.innerText,
                url: r.querySelector('.result__url')?.innerText,
                snippet: r.querySelector('.result__snippet')?.innerText
            }))
        """)
        return results
    
    async def fill_form(self, selectors_values: Dict[str, str]) -> bool:
        """Fill and optionally submit a form."""
        for selector, value in selectors_values.items():
            await self.page.fill(selector, value)
        return True
    
    async def extract_text(self, url: str) -> str:
        """Navigate to URL and extract main text content."""
        await self.navigate(url)
        return await self.page.evaluate("""
            () => {
                const article = document.querySelector('article') || document.body;
                return article.innerText.slice(0, 5000);
            }
        """)
    
    async def close(self):
        if self.browser:
            await self.browser.close()
        if hasattr(self, "playwright"):
            await self.playwright.stop()
```

### 10.3 Code Execution Sandbox

```python
# nova-exec/src/nova_exec/code.py

import asyncio
import tempfile
import os
from pathlib import Path

class CodeExecutor:
    """Sandboxed Python code execution with timeout."""
    
    TIMEOUT = 30  # seconds
    MAX_OUTPUT = 10000  # characters
    
    # Blocked imports for security
    BLOCKED = [
        "os.system", "subprocess.call", "eval(", "__import__",
        "open('/etc'", "open('/root'", "socket.connect"
    ]
    
    async def execute_python(self, code: str, context: dict = {}) -> dict:
        """Execute Python code in a temp directory sandbox."""
        
        # Basic security scan
        for blocked in self.BLOCKED:
            if blocked in code:
                return {
                    "success": False,
                    "error": f"Blocked operation: {blocked}",
                    "output": ""
                }
        
        with tempfile.TemporaryDirectory() as tmpdir:
            # Write code to temp file
            code_file = Path(tmpdir) / "code.py"
            code_file.write_text(code)
            
            try:
                proc = await asyncio.create_subprocess_exec(
                    "python3", str(code_file),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=tmpdir,
                    env={**os.environ, "PYTHONPATH": ""}
                )
                
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=self.TIMEOUT
                )
                
                return {
                    "success": proc.returncode == 0,
                    "output": stdout.decode()[:self.MAX_OUTPUT],
                    "error": stderr.decode()[:2000] if stderr else ""
                }
                
            except asyncio.TimeoutError:
                proc.kill()
                return {
                    "success": False,
                    "error": f"Execution timed out after {self.TIMEOUT}s",
                    "output": ""
                }
```

---

## 11. Phase 7 — World Model and Memory

### 11.1 SQLite World Model

```python
# nova-core/src/nova_core/memory/world_model.py

import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS interactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    intent TEXT NOT NULL,
    response TEXT,
    actions_taken TEXT,  -- JSON array
    source TEXT,         -- voice | text | shell
    success INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,  -- person | project | file | app | website
    metadata TEXT,       -- JSON
    last_seen TEXT,
    mention_count INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS files_touched (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT UNIQUE NOT NULL,
    name TEXT,
    last_accessed TEXT,
    access_count INTEGER DEFAULT 1,
    tags TEXT  -- JSON array
);

CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_interactions_timestamp ON interactions(timestamp);
CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(name);
CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(type);
"""

class WorldModel:
    """SQLite-backed world model — persistent knowledge about the user."""
    
    DB_PATH = Path.home() / ".nova" / "world.db"
    
    def __init__(self):
        self.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.DB_PATH), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()
    
    async def record_interaction(self, intent: str, result: dict) -> int:
        cursor = self.conn.execute(
            """INSERT INTO interactions (timestamp, intent, response, actions_taken, source)
               VALUES (?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                intent,
                result.get("response", ""),
                json.dumps(result.get("actions", [])),
                result.get("source", "text")
            )
        )
        self.conn.commit()
        return cursor.lastrowid
    
    async def recent_files(self, limit: int = 10) -> List[Dict]:
        rows = self.conn.execute(
            "SELECT path, name, last_accessed, access_count FROM files_touched "
            "ORDER BY last_accessed DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
    
    async def relevant_memories(self, query: str, limit: int = 5) -> List[Dict]:
        """Simple keyword-based memory retrieval. Vector search handled by ChromaDB."""
        words = query.lower().split()
        like_clauses = " OR ".join(f"intent LIKE ?" for _ in words)
        params = [f"%{w}%" for w in words] + [limit]
        
        rows = self.conn.execute(
            f"SELECT intent, response, timestamp FROM interactions "
            f"WHERE {like_clauses} ORDER BY timestamp DESC LIMIT ?",
            params
        ).fetchall()
        return [dict(r) for r in rows]
    
    async def set_preference(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO user_preferences (key, value, updated_at) VALUES (?, ?, ?)",
            (key, value, datetime.now().isoformat())
        )
        self.conn.commit()
    
    async def get_preference(self, key: str, default: str = "") -> str:
        row = self.conn.execute(
            "SELECT value FROM user_preferences WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default
```

### 11.2 ChromaDB Vector Memory

```python
# nova-core/src/nova_core/memory/vector_store.py

import chromadb
from chromadb.config import Settings
import httpx
from pathlib import Path
from typing import List, Dict
import json

class VectorMemory:
    """ChromaDB-backed semantic memory store."""
    
    PERSIST_DIR = Path.home() / ".nova" / "vectors"
    EMBEDDING_MODEL = "nomic-embed-text"
    
    def __init__(self):
        self.PERSIST_DIR.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(
            path=str(self.PERSIST_DIR),
            settings=Settings(anonymized_telemetry=False)
        )
        
        # Collections
        self.interactions = self.client.get_or_create_collection("interactions")
        self.documents = self.client.get_or_create_collection("documents")
        self.web_pages = self.client.get_or_create_collection("web_pages")
    
    async def embed(self, text: str) -> List[float]:
        """Generate embedding using nomic-embed-text via Ollama."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "http://localhost:11434/api/embeddings",
                json={"model": self.EMBEDDING_MODEL, "prompt": text}
            )
            return response.json()["embedding"]
    
    async def store_interaction(self, intent: str, response: str, id: str) -> None:
        combined = f"User: {intent}\nNOVA: {response}"
        embedding = await self.embed(combined)
        
        self.interactions.add(
            embeddings=[embedding],
            documents=[combined],
            ids=[id],
            metadatas=[{"intent": intent, "type": "interaction"}]
        )
    
    async def search(
        self, query: str, collection: str = "interactions", n: int = 5
    ) -> List[Dict]:
        """Semantic search across stored memories."""
        embedding = await self.embed(query)
        col = getattr(self, collection)
        
        results = col.query(
            query_embeddings=[embedding],
            n_results=min(n, col.count())
        )
        
        if not results["documents"][0]:
            return []
        
        return [
            {
                "document": doc,
                "metadata": meta,
                "distance": dist
            }
            for doc, meta, dist in zip(
                results["documents"][0],
                results["metadatas"][0],
                results["distances"][0]
            )
        ]
    
    async def store_document(self, path: str, content: str) -> None:
        """Store a document for semantic retrieval."""
        chunks = self._chunk_text(content)
        embeddings = [await self.embed(chunk) for chunk in chunks]
        
        self.documents.add(
            embeddings=embeddings,
            documents=chunks,
            ids=[f"{path}_{i}" for i in range(len(chunks))],
            metadatas=[{"path": path, "chunk": i} for i in range(len(chunks))]
        )
    
    def _chunk_text(self, text: str, chunk_size: int = 512) -> List[str]:
        """Split text into overlapping chunks for storage."""
        words = text.split()
        chunks = []
        for i in range(0, len(words), chunk_size - 64):
            chunk = " ".join(words[i:i + chunk_size])
            chunks.append(chunk)
        return chunks
```

---

## 12. Phase 8 — Shell and UI Layer

### 12.1 Hyprland Configuration

```bash
# config/hyprland.conf

# Monitor setup
monitor=,preferred,auto,1

# NOVA-specific keybindings
bind=SUPER,SPACE,exec,nova-shell command-palette   # Main command palette
bind=SUPER,N,exec,nova-shell toggle-sidebar        # Toggle ambient sidebar
bind=SUPER,SHIFT,S,exec,nova-shell screenshot-ask  # Screenshot + ask NOVA

# Voice activation (backup to wake word)
bind=SUPER,V,exec,pkill -SIGUSR1 nova-voice

# Standard keybindings
bind=SUPER,Return,exec,foot                        # Terminal
bind=SUPER,Q,killactive
bind=SUPER,F,fullscreen
bind=SUPER,Tab,cyclenext

# Window rules
windowrulev2=float,class:nova-shell
windowrulev2=pin,class:nova-sidebar
windowrulev2=move 0 0,class:nova-sidebar
windowrulev2=size 380 100%,class:nova-sidebar

# Animations
animations {
    enabled = yes
    bezier = nova, 0.05, 0.9, 0.1, 1.05
    animation = windows, 1, 5, nova
    animation = fade, 1, 3, default
}

# General
general {
    gaps_in = 8
    gaps_out = 16
    border_size = 1
    col.active_border = rgba(7F77DDff)
    col.inactive_border = rgba(2C2C2Aaa)
}
```

### 12.2 Shell Command Palette (GTK4)

```python
# nova-shell/src/main.py

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gdk
import httpx
import asyncio
import threading

class CommandPalette(Adw.ApplicationWindow):
    """Main NOVA command palette — floating overlay."""
    
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title("NOVA")
        self.set_default_size(680, 64)
        self.set_decorated(False)
        
        # Apply nova CSS theme
        css = Gtk.CssProvider()
        css.load_from_string(NOVA_CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        
        # Layout
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(box)
        
        # Input row
        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        input_row.add_css_class("nova-input-row")
        box.append(input_row)
        
        # Nova indicator dot
        self.status_dot = Gtk.Label(label="●")
        self.status_dot.add_css_class("nova-dot")
        input_row.append(self.status_dot)
        
        # Text input
        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.set_placeholder_text("Ask NOVA anything...")
        self.entry.add_css_class("nova-entry")
        self.entry.connect("activate", self.on_submit)
        input_row.append(self.entry)
        
        # Results area
        self.results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.results_box.add_css_class("nova-results")
        box.append(self.results_box)
        
        # Keyboard shortcuts
        self.connect("close-request", lambda w: w.hide() or True)
        
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self.on_key_press)
        self.add_controller(key_ctrl)
    
    def on_key_press(self, ctrl, keyval, keycode, state):
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False
    
    def on_submit(self, entry):
        text = entry.get_text().strip()
        if not text:
            return
        
        entry.set_text("")
        self._set_thinking()
        
        # Send to nova-core in background thread
        threading.Thread(
            target=self._send_intent,
            args=(text,),
            daemon=True
        ).start()
    
    def _set_thinking(self):
        self.status_dot.add_css_class("nova-dot-thinking")
    
    def _set_ready(self):
        self.status_dot.remove_css_class("nova-dot-thinking")
    
    def _send_intent(self, text: str):
        try:
            response = httpx.post(
                "http://localhost:8765/intent",
                json={"text": text, "source": "shell"},
                timeout=30.0
            )
            result = response.json()
            
            GLib.idle_add(self._show_result, result)
        except Exception as e:
            GLib.idle_add(self._show_error, str(e))
    
    def _show_result(self, result: dict):
        self._set_ready()
        self._clear_results()
        
        # Show response
        response_label = Gtk.Label(label=result.get("response", ""))
        response_label.set_wrap(True)
        response_label.set_xalign(0)
        response_label.add_css_class("nova-response")
        self.results_box.append(response_label)
        
        # Show actions taken
        for action in result.get("actions", [])[:3]:
            action_label = Gtk.Label(label=f"↳ {action.get('description', '')}")
            action_label.add_css_class("nova-action")
            action_label.set_xalign(0)
            self.results_box.append(action_label)
        
        self.set_default_size(680, -1)
    
    def _clear_results(self):
        child = self.results_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.results_box.remove(child)
            child = next_child

NOVA_CSS = """
window {
    background: rgba(18, 18, 20, 0.95);
    border-radius: 16px;
    border: 1px solid rgba(127, 119, 221, 0.3);
}
.nova-input-row {
    padding: 16px 20px;
}
.nova-entry {
    background: transparent;
    border: none;
    color: #F1EFE8;
    font-size: 18px;
    caret-color: #7F77DD;
}
.nova-entry:focus {
    outline: none;
    box-shadow: none;
}
.nova-dot {
    color: #7F77DD;
    font-size: 12px;
}
.nova-dot-thinking {
    color: #EF9F27;
    animation: pulse 1s ease-in-out infinite;
}
.nova-results {
    padding: 0 20px 16px;
    border-top: 1px solid rgba(127, 119, 221, 0.15);
}
.nova-response {
    color: #D3D1C7;
    font-size: 14px;
    padding-top: 12px;
    line-height: 1.6;
}
.nova-action {
    color: #7F77DD;
    font-size: 12px;
    padding-top: 4px;
}
"""
```

---

## 13. Phase 9 — Privacy and Security

### 13.1 Encrypted Context Store

```python
# nova-core/src/nova_core/security/encrypted_store.py

from cryptography.fernet import Fernet
from pathlib import Path
import keyring
import json

class EncryptedStore:
    """Fernet-encrypted storage for sensitive user context."""
    
    SERVICE = "nova-os"
    
    def __init__(self):
        key = keyring.get_password(self.SERVICE, "encryption_key")
        if not key:
            key = Fernet.generate_key().decode()
            keyring.set_password(self.SERVICE, "encryption_key", key)
        self.fernet = Fernet(key.encode())
    
    def encrypt(self, data: dict) -> bytes:
        return self.fernet.encrypt(json.dumps(data).encode())
    
    def decrypt(self, data: bytes) -> dict:
        return json.loads(self.fernet.decrypt(data))
```

### 13.2 Action Audit Log

```python
# nova-core/src/nova_core/security/audit.py

import sqlite3
import json
from datetime import datetime
from pathlib import Path

class AuditLog:
    """Immutable log of every action NOVA takes. User can review and undo."""
    
    LOG_PATH = Path.home() / ".nova" / "audit.db"
    
    def __init__(self):
        self.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.LOG_PATH))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                intent TEXT NOT NULL,
                action_type TEXT NOT NULL,
                action_details TEXT NOT NULL,
                reversible INTEGER DEFAULT 0,
                reversed INTEGER DEFAULT 0,
                undo_data TEXT
            )
        """)
        conn.commit()
        self.conn = conn
    
    def log(self, intent: str, action_type: str, details: dict,
            reversible: bool = False, undo_data: dict = None) -> int:
        cursor = self.conn.execute(
            """INSERT INTO actions
               (timestamp, intent, action_type, action_details, reversible, undo_data)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                intent,
                action_type,
                json.dumps(details),
                int(reversible),
                json.dumps(undo_data) if undo_data else None
            )
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def get_recent(self, limit: int = 20) -> list:
        rows = self.conn.execute(
            "SELECT * FROM actions ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(zip([col[0] for col in self.conn.description], row)) for row in rows]
```

### 13.3 Cloud Consent Manager

```python
# nova-core/src/nova_core/security/consent.py

from enum import Enum
from typing import Set

class DataType(Enum):
    SCREEN_CONTENT = "screen_content"
    FILE_CONTENT = "file_content"
    CLIPBOARD = "clipboard"
    CALENDAR = "calendar"
    EMAIL = "email"
    LOCATION = "location"

class ConsentManager:
    """Manages user consent for sending data to cloud AI."""
    
    def __init__(self, allowed_types: Set[DataType] = None):
        # Default: allow nothing to cloud
        self.allowed_types = allowed_types or set()
    
    def can_send_to_cloud(self, data_type: DataType) -> bool:
        return data_type in self.allowed_types
    
    def strip_sensitive(self, context: dict) -> dict:
        """Remove data types not consented to before cloud API call."""
        cleaned = {}
        for key, value in context.items():
            if key == "screen" and not self.can_send_to_cloud(DataType.SCREEN_CONTENT):
                cleaned[key] = "[Screen content not shared — local only]"
            elif key == "files" and not self.can_send_to_cloud(DataType.FILE_CONTENT):
                cleaned[key] = "[File content not shared]"
            else:
                cleaned[key] = value
        return cleaned
```

---

## 14. Phase 10 — Packaging and Distribution

### 14.1 systemd Services

```ini
# config/systemd/nova-core.service

[Unit]
Description=NOVA Intelligence Core
After=network.target ollama.service
Wants=ollama.service

[Service]
Type=simple
User=%i
WorkingDirectory=/opt/nova
ExecStart=/opt/nova/venv/bin/python -m nova_core.main
Restart=always
RestartSec=3
Environment=PYTHONPATH=/opt/nova/src

[Install]
WantedBy=multi-user.target
```

### 14.2 One-Command Installer

```bash
#!/usr/bin/env bash
# install.sh — NOVA OS installer

set -euo pipefail

NOVA_HOME="/opt/nova"
NOVA_USER="${USER}"

echo "╔══════════════════════════════════════╗"
echo "║         NOVA OS Installer            ║"
echo "║   AI-Native Ubuntu Distribution      ║"
echo "╚══════════════════════════════════════╝"
echo ""

# Check prerequisites
check_gpu() {
    if ! nvidia-smi &>/dev/null; then
        echo "ERROR: NVIDIA GPU not detected. Run install-nvidia.sh first."
        exit 1
    fi
    echo "✓ GPU detected: $(nvidia-smi --query-gpu=name --format=csv,noheader)"
}

install_base() {
    echo "→ Installing base packages..."
    sudo apt install -y \
        python3.12 python3.12-venv python3-pip \
        portaudio19-dev libgtk-4-dev libadwaita-1-dev \
        xdotool at-spi2-core grim slurp wl-clipboard \
        sqlite3
}

install_ollama() {
    echo "→ Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh
    sudo systemctl enable --now ollama
    
    echo "→ Pulling AI models (this takes 1-2 hours)..."
    ollama pull llama3.3:70b-instruct-q4_K_M
    ollama pull llama3.2:3b-instruct-q8_0
    ollama pull llava:34b-v1.6-q4_K_M
    ollama pull nomic-embed-text
}

setup_nova() {
    echo "→ Setting up NOVA..."
    sudo mkdir -p "$NOVA_HOME"
    sudo chown "$NOVA_USER:$NOVA_USER" "$NOVA_HOME"
    
    python3.12 -m venv "$NOVA_HOME/venv"
    "$NOVA_HOME/venv/bin/pip" install -e "$PWD/nova-core[all]"
    "$NOVA_HOME/venv/bin/pip" install -e "$PWD/nova-voice[all]"
    "$NOVA_HOME/venv/bin/pip" install -e "$PWD/nova-exec[all]"
    "$NOVA_HOME/venv/bin/pip" install -e "$PWD/nova-shell[all]"
    
    mkdir -p ~/.nova ~/.config/hypr
    cp config/hyprland.conf ~/.config/hypr/
    
    for service in nova-core nova-voice nova-screen nova-exec; do
        sudo cp "config/systemd/${service}.service" /etc/systemd/system/
        sudo sed -i "s/%i/$NOVA_USER/g" "/etc/systemd/system/${service}.service"
    done
    
    sudo systemctl daemon-reload
    sudo systemctl enable nova-core nova-voice nova-screen nova-exec
}

main() {
    check_gpu
    install_base
    install_ollama
    setup_nova
    
    echo ""
    echo "✓ NOVA OS installed successfully!"
    echo ""
    echo "Start NOVA:  sudo systemctl start nova-core nova-voice nova-screen"
    echo "Status:      nova-status"
    echo "Logs:        journalctl -u nova-core -f"
}

main "$@"
```

---

## 15. API Reference

### nova-core REST API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/intent` | Submit natural language intent |
| `GET` | `/context` | Get current OS context snapshot |
| `GET` | `/memory/search?q=` | Semantic search across memories |
| `GET` | `/memory/recent` | Recent interactions |
| `POST` | `/memory/forget` | Delete a memory entry |
| `GET` | `/health` | Service health check |
| `WS` | `/ws/voice` | Voice pipeline WebSocket |
| `WS` | `/ws/shell` | Shell real-time updates |
| `GET` | `/audit` | List recent NOVA actions |
| `POST` | `/audit/{id}/undo` | Undo a reversible action |

### Intent Payload

```json
{
  "text": "Send the Q3 report to Sarah",
  "source": "voice",
  "context_override": {}
}
```

### Intent Response

```json
{
  "response": "I found the Q3 report and drafted an email to Sarah Chen. Ready to send?",
  "voice_response": "Found the report. Ready to send to Sarah?",
  "actions": [
    {
      "type": "file_search",
      "description": "Found Q3_Report_2025.pdf in ~/Documents",
      "success": true
    },
    {
      "type": "email_draft",
      "description": "Drafted email to sarah@company.com",
      "success": true,
      "reversible": true
    }
  ],
  "needs_confirmation": true,
  "confirmation_message": "Send email to sarah@company.com with Q3_Report_2025.pdf attached?"
}
```

---

## 16. Configuration Reference

```toml
# config/nova.toml

[core]
port = 8765
debug = false
log_level = "INFO"

[models]
primary = "nova-brain"          # Local 70B
fast = "llama3.2:3b-instruct-q8_0"
code = "qwen2.5-coder:32b-instruct-q4_K_M"
vision = "llava:34b-v1.6-q4_K_M"
embeddings = "nomic-embed-text"
cloud = "claude-sonnet-4-6"        # Anthropic API

[routing]
prefer_local = true             # Use local model when possible
cloud_threshold = "complex"     # When to use cloud: complex | always | never
require_internet_for_cloud = true

[voice]
wake_words = ["hey nova", "nova"]
stt_model = "large-v3"
tts_voice = "af_nova"
tts_speed = 1.0
mic_device = "default"

[screen]
capture_interval = 3            # seconds
enable_vision = true
store_screenshots = false       # Privacy: don't store raw screenshots

[privacy]
local_only = true               # Never send data to cloud by default
allowed_cloud_data = []         # Data types user has consented to share
encrypt_context_store = true
audit_all_actions = true

[anthropic]
api_key = ""                    # Set via ANTHROPIC_API_KEY env var
model = "claude-sonnet-4-6"

[paths]
nova_home = "~/.nova"
models_dir = "/opt/nova/models"
log_dir = "~/.nova/logs"
```

---

## 17. Testing Strategy

### Unit Tests

```bash
# Run all tests
cd nova-core && python -m pytest tests/ -v

# Test specific components
python -m pytest tests/test_router.py -v
python -m pytest tests/test_world_model.py -v
python -m pytest tests/test_safety.py -v
```

### Integration Test: Voice → Core → Execution

```python
# tests/integration/test_voice_to_action.py

import pytest
import httpx

async def test_simple_intent():
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "http://localhost:8765/intent",
            json={"text": "What time is it?", "source": "test"}
        )
    assert response.status_code == 200
    data = response.json()
    assert "response" in data
    assert len(data["response"]) > 0

async def test_dangerous_intent_requires_confirmation():
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "http://localhost:8765/intent",
            json={"text": "Delete all files in Downloads", "source": "test"}
        )
    data = response.json()
    assert data["needs_confirmation"] == True
```

---

## 18. Roadmap

### Version 0.1 — Voice Foundation (Month 1-2)
- [ ] Ubuntu minimal + NVIDIA + Ollama setup
- [ ] Voice pipeline (wake word + STT + TTS)
- [ ] Basic intent handling (answer questions)
- [ ] Nova command palette (GTK4)

### Version 0.2 — Eyes Open (Month 2-3)
- [ ] Screen context engine (LLaVA)
- [ ] "What am I looking at?" commands
- [ ] Clipboard awareness
- [ ] File activity tracking

### Version 0.3 — Hands On (Month 3-5)
- [ ] App control (xdotool + AT-SPI)
- [ ] Browser automation (Playwright)
- [ ] Code execution sandbox
- [ ] File operations

### Version 0.4 — Memory and Learning (Month 5-7)
- [ ] ChromaDB vector memory
- [ ] World model (SQLite)
- [ ] Preference learning
- [ ] Proactive suggestions

### Version 0.5 — Full Shell (Month 7-10)
- [ ] Hyprland custom config
- [ ] Ambient sidebar
- [ ] Activity feed
- [ ] Workspace AI management

### Version 1.0 — Distributable (Month 10-12)
- [ ] Custom Ubuntu ISO generation
- [ ] One-command installer
- [ ] First-run onboarding flow
- [ ] Documentation site

---

*NOVA OS — Built by Arrnaya | github.com/arrnaya*  
*License: MIT | All components are open source*

---

## Phase 11 — Security Fortress

### 11.1 Architecture Overview

NOVA OS implements a **10-layer defense-in-depth security architecture**. No single layer is trusted; breach of one does not compromise the system.

```
┌─────────────────────────────────────────────────────────────────┐
│                    SECURITY FORTRESS                              │
│                                                                   │
│  Layer 1  │  Input Validation      — Schema, path traversal      │
│  Layer 2  │  Authentication        — Session tokens, RBAC        │
│  Layer 3  │  Authorization         — Capability-based access     │
│  Layer 4  │  Sandbox               — seccomp-bpf, namespaces     │
│  Layer 5  │  Encryption            — AES-256-GCM + ChaCha20      │
│  Layer 6  │  Network Security      — TLS 1.3, egress filtering   │
│  Layer 7  │  Integrity Monitoring  — File HMAC, tamper detection │
│  Layer 8  │  Threat Detection      — Behavioral anomaly detection│
│  Layer 9  │  Audit Logging         — Immutable SQLite trail      │
│  Layer 10 │  Recovery              — Encrypted backup, rollback  │
└─────────────────────────────────────────────────────────────────┘
```

### 11.2 Crypto Guard

The `crypto-guard` package provides hardened cryptographic primitives:

| Primitive | Algorithm | Purpose |
|---|---|---|
| Symmetric encryption | AES-256-GCM + ChaCha20-Poly1305 | Dual-layer data encryption |
| Key derivation | Argon2id (t=3, m=64MiB, p=4) | Password hashing |
| Signing | Ed25519 | Update manifest signatures |
| Hashing | BLAKE2b, SHA3-512 | Integrity verification |
| Random | CSPRNG with entropy checks | Key generation |
| Secure memory | Multi-pass zeroization | Secret cleanup |

### 11.3 Crypto Wallet Protection

Seven-layer protection for cryptocurrency assets:

1. **Clipboard Guard** — Detects address swap attacks
2. **Address Book** — Encrypted, checksum-validated addresses
3. **Transaction Validator** — Gas analysis, infinite approval detection, contract verification
4. **Phishing Detector** — Typosquatting, SSL validation, suspicious dApp detection
5. **Extension Scanner** — Malicious browser extension detection
6. **Sandbox** — Wallet app isolation via seccomp/namespace
7. **Hardware Wallet Bridge** — Ledger/Trezor integration stub

---

## Phase 12 — Self-Upgrade System

### 12.1 Architecture

NOVA OS can upgrade its own code and AI models without manual intervention:

| Component | Technology | Safety |
|---|---|---|
| Manifest | Ed25519-signed JSON | Cryptographic verification |
| Download | HTTPS + streaming hash | SHA-256/BLAKE2b verification |
| Snapshot | btrfs/ZFS/overlayfs | Atomic rollback on failure |
| Health Check | Multi-phase validation | Automatic rollback if unhealthy |
| Consent Gate | User confirmation | Critical updates require approval |

### 12.2 REST API

- `POST /upgrade/check` — Fetch and verify update manifest
- `POST /upgrade/apply` — Perform full upgrade with snapshot
- `POST /upgrade/rollback` — Rollback to previous snapshot
- `GET /upgrade/status` — Current version and phase

---

## Phase 13 — Performance Optimizer

### 13.1 Goals

- **1000x performance** through intelligent resource management
- Zero-downtime GPU/CPU scheduling
- Thermal emergency protection
- Automatic service recovery

### 13.2 Subsystems

| Subsystem | Function |
|---|---|
| GPU Manager | VRAM pressure assessment, model offloading |
| CPU Scheduler | Affinity pinning, nice-value adjustment |
| Memory Pressure | Swap detection, cache dropping, OOM prevention |
| Thermal Guard | Temperature monitoring, emergency throttling |
| Cache Optimizer | Screenshot buffer, vector store, Ollama cache trimming |
| Model Tuner | Dynamic context/batch size based on load |

---

## Phase 14 — OS Awareness Engine

### 14.1 Monitoring Scope

NOVA OS continuously monitors its base Ubuntu 26.04 environment:

- **Resources**: CPU, memory, disk, network, GPU (5s interval)
- **Hardware**: Temperatures, fans, voltages (15s interval)
- **Processes**: NOVA services, zombies, resource hogs (30s interval)
- **Security**: Firewall, MAC, SSH config, failed logins, kernel hardening (5min interval)

### 14.2 Integration

OS state is injected into every LLM intent as `[CONTEXT]` — the AI knows exactly what the system is doing.

---

## Phase 15 — Utility Generator & Integration Manager

### 15.1 Secure Utility Building

NOVA OS can build new utilities on-demand within a sandboxed environment:
- Code generation with security review
- Sandboxed execution (seccomp, namespace, RLIMIT)
- Automatic dependency analysis
- Integrity verification before deployment

### 15.2 Integration Manager

Manages third-party integrations (email, cloud APIs, version control):
- Encrypted credential storage
- HMAC integrity verification
- Scoped access control
- Immutable audit logging
- Secret rotation

---

## Appendix: Service Port Map

| Service | Port | Protocol |
|---|---|---|
| nova-core | 8765 | HTTP + WebSocket |
| nova-voice | 8766 | WebSocket |
| nova-screen | 8767 | HTTP |
| nova-exec | 8768 | HTTP |
| nova-performance | 8769 | HTTP |
| nova-utility | 8770 | HTTP |
| nova-upgrade | 8771 | HTTP |
| ollama | 11434 | HTTP |

*NOVA OS — Security First. Performance Second. Intelligence Always.*
