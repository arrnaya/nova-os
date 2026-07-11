# NOVA OS

> **Your computer finally knows who you are.**
>
> An AI-native operating system built on Ubuntu — where intent replaces applications, and your machine thinks with you.

---

## Vision

NOVA OS is not a chatbot bolted onto a Linux desktop. It is a fundamentally different computing paradigm where **intent replaces applications** as the primary abstraction. Instead of managing apps, windows, and files, you state goals in natural language and the OS figures out how to achieve them.

### Core Design Principles

| Principle | What it means |
|---|---|
| **Intent over apps** | "Send John the report" not "open Mail, attach file, type address, click send" |
| **Local first** | 70B model runs entirely on GPU — no data leaves the machine by default |
| **Proactive not reactive** | OS surfaces relevant information before you ask |
| **Persistent memory** | Knows your history, preferences, relationships, projects across all sessions |
| **Transparent agency** | Every action the OS takes is logged and reversible |
| **Privacy by architecture** | Encrypted context store, explicit consent for any cloud processing |

### What Makes This Different

- Runs a frontier-class model **locally** on your GPU — zero cloud dependency for daily use
- Sees your **entire screen** in real time as persistent context
- Has **multi-agent task decomposition** — complex tasks get broken into parallel sub-tasks
- Builds a **world model** of your life over time — people, projects, deadlines, preferences
- Can **execute** across your entire system, not just answer questions
- Completely **open source** — you own everything, modify everything

---

## Features

- **Voice-First Interaction** — Say "Hey Nova" and talk naturally. Local wake word detection, Whisper speech-to-text, and Kokoro text-to-speech.
- **Screen Perception** — NOVA sees your screen in real time using LLaVA vision models. Ask "What am I looking at?" and get detailed answers.
- **Multi-Agent Planner** — LangGraph-based task planner that breaks complex intents into parallel sub-tasks executed by specialized agents.
- **Persistent Memory** — SQLite world model + ChromaDB vector memory remembers everything: people, projects, files, preferences.
- **Intelligent Model Routing** — Automatically selects the right model for each task: instant 3B for simple commands, 70B for conversation, Claude for complex reasoning.
- **Full Execution Layer** — Control applications, browse the web, execute code, manage files — all through natural language.
- **Privacy-First Architecture** — All data stays local by default. Encrypted stores, audit logs, and explicit cloud consent.
- **Beautiful GTK4 Shell** — Dark, minimal UI with command palette, ambient sidebar, and activity feed — built on the NOVA design system.

---

## Hardware Requirements

| Component | Minimum | Recommended |
|---|---|---|
| GPU | NVIDIA RTX 3090 (24 GB) | NVIDIA RTX 5080 (16 GB) |
| RAM | 32 GB | 64 GB |
| CPU | 8 cores | 16 cores (Ryzen 5000+) |
| Storage | 100 GB SSD | 200 GB NVMe |
| Microphone | Any USB mic | Blue Yeti or equivalent |

### Software Requirements

- Ubuntu 26.04 LTS (Server or Minimal)
- NVIDIA drivers 570+ with CUDA 12.4
- Python 3.12+
- Wayland + Hyprland compositor

---

## Quick Start

### One-Command Install

```bash
curl -fsSL https://raw.githubusercontent.com/arrnaya/nova-os/main/install.sh | bash
```

### Manual Install

```bash
# Clone the repository
git clone https://github.com/arrnaya/nova-os.git
cd nova-os

# Install everything
make install

# Start all services
make start

# Check status
make logs
```

### Verify Installation

```bash
# Check GPU is detected
nvidia-smi

# Check Ollama is running
curl http://localhost:11434/api/tags

# Check NOVA core health
curl http://localhost:8765/health

# Test a simple intent
curl -X POST http://localhost:8765/intent \
  -H "Content-Type: application/json" \
  -d '{"text": "What time is it?", "source": "test"}'
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         USER INTENT LAYER                           │
│   Voice ──── Text ──── Gesture ──── Hotkey ──── Ambient trigger    │
└─────────────────────┬───────────────────────────────────────────────┘
                       │
┌─────────────────────▼───────────────────────────────────────────────┐
│                    NOVA INTELLIGENCE CORE                           │
│   nova-core (Python FastAPI service, always running)              │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐             │
│  │  Intent      │  │  Task        │  │  Agent       │             │
│  │  Parser      │──│  Planner     │──│  Router      │             │
│  │  (LangChain) │  │  (LangGraph) │  │              │             │
│  └──────────────┘  └──────────────┘  └──────┬───────┘             │
│                                              │                      │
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
│                         SHELL AND UI LAYER                        │
│   Hyprland compositor + nova-shell (GTK4/Python)                   │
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

### Service Communication

| Service | Port | Protocol | Connects To |
|---|---|---|---|
| nova-core | 8765 | HTTP/WebSocket | All services |
| nova-voice | 8766 | WebSocket | nova-core |
| nova-screen | 8767 | HTTP | nova-core |
| nova-exec | 8768 | HTTP | nova-core |
| ollama | 11434 | HTTP | nova-core |

### Services

| Service | Description | Key Tech |
|---|---|---|
| **nova-core** | Intelligence core — intent parsing, planning, routing | FastAPI, LangChain, LangGraph, Pydantic |
| **nova-voice** | Voice pipeline — wake word, STT, TTS | faster-whisper, pvporcupine, kokoro-onnx |
| **nova-screen** | Screen perception — capture + vision analysis | grim/scrot, LLaVA via Ollama |
| **nova-exec** | Execution layer — OS control, browser, code | xdotool, AT-SPI, Playwright |
| **nova-shell** | UI layer — command palette, sidebar, activity | GTK4, PyGObject, Adwaita |

---

## Model Selection

| Task | Model | Location | Latency |
|---|---|---|---|
| Conversational AI | Llama 3.3 70B Q4_K_M | Local GPU | ~40 tok/s |
| Instant responses | Llama 3.2 3B Q8_0 | Local GPU | <100ms |
| Code generation | Qwen2.5-Coder 32B Q4 | Local GPU | ~25 tok/s |
| Screen understanding | LLaVA 1.6 34B | Local GPU | ~2s/frame |
| Embeddings | nomic-embed-text | Local GPU | <50ms |
| Complex reasoning | Claude Sonnet 4.6 | Cloud API | ~2-5s |
| Speech to text | Whisper large-v3 | Local GPU | ~0.3x realtime |
| Text to speech | Kokoro 82M | Local CPU | ~50ms/sentence |

---

## Development

```bash
# Install dev dependencies
make install

# Start all services in development mode
make start

# Run tests
make test

# View logs
make logs

# Restart services
make restart

# Stop all services
make stop

# Clean build artifacts
make clean
```

---

## Documentation

- [API Reference](docs/api.md) — Complete REST and WebSocket API documentation
- [Configuration Guide](docs/configuration.md) — All configuration options explained
- [Contributing Guide](docs/contributing.md) — How to contribute to NOVA OS

---

## Roadmap

### Version 0.1 — Voice Foundation (Month 1-2)
- Ubuntu minimal + NVIDIA + Ollama setup
- Voice pipeline (wake word + STT + TTS)
- Basic intent handling (answer questions)
- Nova command palette (GTK4)

### Version 0.2 — Eyes Open (Month 2-3)
- Screen context engine (LLaVA)
- "What am I looking at?" commands
- Clipboard awareness
- File activity tracking

### Version 0.3 — Hands On (Month 3-5)
- App control (xdotool + AT-SPI)
- Browser automation (Playwright)
- Code execution sandbox
- File operations

### Version 0.4 — Memory and Learning (Month 5-7)
- ChromaDB vector memory
- World model (SQLite)
- Preference learning
- Proactive suggestions

### Version 0.5 — Full Shell (Month 7-10)
- Hyprland custom config
- Ambient sidebar
- Activity feed
- Workspace AI management

### Version 1.0 — Distributable (Month 10-12)
- Custom Ubuntu ISO generation
- One-command installer
- First-run onboarding flow
- Documentation site

---

## License

MIT License — All components are open source. See [LICENSE](LICENSE) for details.

---

> Built by **Arrnaya** (Arun Kumar Yadav)  
> [github.com/arrnaya](https://github.com/arrnaya) · [arrnaya.com](https://arrnaya.com)
>
> *NOVA OS is designed for people who believe their computer should work for them, not the other way around.*
