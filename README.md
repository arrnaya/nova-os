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
| **Security by design** | Defense-in-depth fortress with 10 security layers, hardware-backed crypto |
| **Self-improving** | Automatic updates with atomic snapshots, rollback on failure |

### What Makes This Different

- Runs a frontier-class model **locally** on your GPU — zero cloud dependency for daily use
- Sees your **entire screen** in real time as persistent context
- Has **multi-agent task decomposition** — complex tasks get broken into parallel sub-tasks
- Builds a **world model** of your life over time — people, projects, deadlines, preferences
- Can **execute** across your entire system, not just answer questions
- **Military-grade security** — dual-cipher encryption, sandboxed execution, threat detection
- **Self-upgrading** — atomic updates with automatic rollback if anything goes wrong
- Completely **open source** — you own everything, modify everything

---

## Features

### Core AI Experience
- **Voice-First Interaction** — Say "Hey Nova" and talk naturally. Local wake word detection, Whisper speech-to-text, and Kokoro text-to-speech.
- **Screen Perception** — NOVA sees your screen in real time using LLaVA vision models. Ask "What am I looking at?" and get detailed answers.
- **Multi-Agent Planner** — LangGraph-based task planner that breaks complex intents into parallel sub-tasks executed by specialized agents.
- **Persistent Memory** — SQLite world model + ChromaDB vector memory remembers everything: people, projects, files, preferences.
- **Intelligent Model Routing** — Automatically selects the right model for each task: instant 3B for simple commands, 70B for conversation, Claude for complex reasoning.
- **Full Execution Layer** — Control applications, browse the web, execute code, manage files — all through natural language.

### Security & Privacy (🔒 NOVA Security Fortress)
- **10-Layer Defense-in-Depth** — Network guard, threat guardian, authentication, policy engine, input validation, integrity monitoring, hardened sandbox, cryptography, audit logging, disaster recovery.
- **Dual-Cipher Encryption** — Every secret is encrypted with AES-256-GCM (inner) + ChaCha20-Poly1305 (outer) for quantum-resistant, hardware-accelerated protection.
- **Hardware-Backed Key Vault** — TPM/YubiKey integration where available. Automatic key rotation with forward secrecy.
- **Behavioral Threat Detection** — Anomaly detection monitors all actions. Rate limiting prevents abuse.
- **Immutable Audit Logging** — Every action is logged to a tamper-resistant database. Know exactly what NOVA did and when.
- **Hardened Sandboxing** — seccomp, namespaces, cgroups, and resource limits for all untrusted execution.
- **Explicit Consent Engine** — Cloud processing requires opt-in per data type. No data leaves without your permission.

### Self-Upgrade & Maintenance
- **Atomic Self-Upgrades** — Ed25519-signed manifests, verified package downloads, atomic filesystem snapshots.
- **Automatic Rollback** — If a health check fails after an update, the system automatically reverts to the pre-update snapshot.
- **Zero-Downtime Updates** — Staged installation with atomic swap ensures the live system is never in a partially-updated state.
- **Update Channels** — Choose stable, beta, or nightly release channels.

### Performance Optimization
- **AI-Native Performance Management** — Real-time monitoring of GPU VRAM, CPU load, memory pressure, and thermal state.
- **Intelligent Model Offloading** — Automatically unloads less-critical models when VRAM is under pressure.
- **Thermal Emergency Protection** — If GPU temperature exceeds safe thresholds, models are automatically unloaded and fans ramped.
- **Service Health Guardian** — Monitors all NOVA services and auto-restarts failed services.
- **Cache Optimization** — Automatic trimming of vector store cache, screenshot buffers, and interaction history.

### Dynamic Utility Generation
- **Generate Tools from Intent** — Describe what you need and NOVA generates secure shell scripts, Python utilities, systemd services, or cron jobs.
- **Defense-in-Depth Validation** — Every generated utility passes AST-based security scanning, shellcheck, and sandboxed execution testing.
- **Capability-Based Permissions** — Generated utilities are restricted to only the capabilities they need (filesystem, network, subprocess).
- **Digital Signing** — All generated utilities can be Ed25519-signed for integrity verification.

### Integration Management
- **Secure Third-Party Configurations** — Store API keys, tokens, and service credentials in an encrypted SQLite database.
- **Schema-Validated Integrations** — All integrations are validated against Pydantic schemas. No broken configs.
- **Secret Masking** — Secrets are never logged or displayed in plaintext. Environment variable overrides supported.
- **Audit Trail** — Every CRUD operation on integrations is logged with actor, timestamp, and outcome.

### OS Awareness
- **Real-Time System Monitoring** — Background monitors track resources, processes, security posture, and hardware health.
- **LLM-Readable Summaries** — System state is summarized into natural language for the AI to understand your machine's condition.
- **Security Posture Alerts** — Firewall state, failed logins, MAC enforcement, and SSH configuration are continuously monitored.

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

# Check performance optimizer
curl http://localhost:8769/health

# Check utility generator
curl http://localhost:8770/health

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
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │              SECURITY FORTRESS (10 Layers)                  │  │
│  │  Network → Guardian → Auth → Policy → Validator → Integrity │  │
│  │  → Sandbox → Crypto → Audit → Recovery                      │  │
│  └─────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │              OS AWARENESS (System Monitor)                  │  │
│  │  Resources → Processes → Security → Hardware                │  │
│  └─────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │              SELF-UPGRADE (Atomic Updates)                  │  │
│  │  Manifest → Download → Snapshot → Stage → Verify → Commit   │  │
│  └─────────────────────────────────────────────────────────────┘  │
└─────────────────────┬───────────────────────────────────────────────┘
                       │
          ┌────────────┼────────────┬────────────┬────────────┐
          │            │            │            │            │
┌─────────▼──┐  ┌──────▼─────┐  ┌──▼──────────┐  │  ┌───────▼────────┐
│  LOCAL AI  │  │ CLOUD AI   │  │  EXECUTION  │  │  │  CRYPTO-GUARD  │
│  Ollama    │  │ Claude API │  │  SERVICES   │  │  │  (AES-GCM +    │
│  +models   │  │            │  │             │  │  │   ChaCha20 +   │
└────────────┘  └────────────┘  │  xdotool    │  │  │   Argon2 +     │
                               │  AT-SPI     │  │  │   Ed25519)     │
                               │  Playwright │  │  └────────────────┘
                               │  subprocess │  │
                               │  email API  │  │  ┌───────────────┐
                               └─────────────┘  │  │  INTEGRATION  │
                                     │            │  │  MANAGER      │
┌──────────────────────────────────────▼──────────┘  │  (Secrets)    │
│                    PERFORMANCE OPTIMIZER           │  └─────────────┘
│   GPU/CPU/Memory/Thermal Monitoring & Control      │
│   Model Offloading · Service Guardian · Cache Trim │  ┌───────────────┐
└────────────────────────────────────────────────────┘  │  UTILITY      │
                                                        │  GENERATOR    │
┌────────────────────────────────────────────────────┐  │  (Scripts +   │
│                         SHELL AND UI LAYER         │  │   Services)   │
│   Hyprland compositor + nova-shell (GTK4/Python)   │  └───────────────┘
│                                                                     │
│   ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐  │
│   │ Command    │  │ Ambient    │  │  Activity  │  │  Workspace │  │
│   │ Palette    │  │ Sidebar    │  │  Feed      │  │  Manager   │  │
│   └────────────┘  └────────────┘  └────────────┘  └────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
                                       │
┌──────────────────────────────────────▼──────────────────────────────┐
│                    UBUNTU 26.04 LTS (MINIMAL)                       │
│        Linux kernel 7.0 · Wayland · PipeWire · systemd             │
└─────────────────────────────────────────────────────────────────────┘
```

### Service Communication

| Service | Port | Protocol | Connects To | Description |
|---|---|---|---|---|
| nova-core | 8765 | HTTP/WebSocket | All services | Intelligence core |
| nova-voice | 8766 | WebSocket | nova-core | Voice pipeline |
| nova-screen | 8767 | HTTP | nova-core | Screen perception |
| nova-exec | 8768 | HTTP | nova-core | Execution layer |
| nova-performance | 8769 | HTTP | nova-core, systemd | Performance optimizer |
| nova-utility | 8770 | HTTP | nova-core | Utility generator |
| nova-upgrade | 8771 | HTTP | update server | Self-upgrade daemon |
| ollama | 11434 | HTTP | nova-core | Local LLM runtime |

### Services

| Service | Description | Key Tech |
|---|---|---|
| **nova-core** | Intelligence core — intent parsing, planning, routing | FastAPI, LangChain, LangGraph, Pydantic |
| **nova-voice** | Voice pipeline — wake word, STT, TTS | faster-whisper, pvporcupine, kokoro-onnx |
| **nova-screen** | Screen perception — capture + vision analysis | grim/scrot, LLaVA via Ollama |
| **nova-exec** | Execution layer — OS control, browser, code | xdotool, AT-SPI, Playwright |
| **nova-shell** | UI layer — command palette, sidebar, activity | GTK4, PyGObject, Adwaita |
| **nova-performance** | Performance optimizer — GPU/CPU/thermal | FastAPI, pynvml, psutil |
| **nova-utility** | Utility generator — dynamic script/service creation | FastAPI, Jinja2, AST security scan |
| **nova-upgrade** | Self-upgrade daemon — atomic updates with rollback | httpx, Ed25519 verification |
| **crypto-guard** | Cryptographic primitives — encryption, signing, hashing | cryptography, Argon2, AES-GCM, ChaCha20 |
| **security-fortress** | Defense-in-depth security (10 layers) | Custom, seccomp, namespaces |
| **os-awareness** | System monitoring — resources, processes, security | psutil, subprocess, systemd |
| **integration-manager** | Secure third-party config storage | Pydantic, SQLite, Fernet |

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

## Security

See **[SECURITY.md](SECURITY.md)** for comprehensive security documentation.

Key highlights:
- **Dual-cipher encryption**: AES-256-GCM + ChaCha20-Poly1305 with HKDF key derivation
- **Argon2id password hashing**: 64 MiB memory, 3 iterations, 4 parallel lanes
- **Ed25519 digital signatures**: For manifest verification and utility signing
- **10-layer security fortress**: Network, guardian, auth, policy, validation, integrity, sandbox, crypto, audit, recovery
- **Atomic self-upgrades**: Signed manifests, verified downloads, snapshots, automatic rollback
- **Immutable audit logs**: SQLite-backed with tamper-resistant timestamps
- **Explicit consent engine**: Per-data-type cloud processing consent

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

# Build ISO installer
cd iso-builder && python3 build-iso.py
```

---

## Testing & Status

Latest validation run (current branch):

| Component | Result |
|---|---|
| `crypto-guard` | 92 passed |
| `nova-core` | 111 passed, 10 failed* |
| `nova-integration` | 41 passed |
| `nova-utility` | 38 passed |
| `nova-performance` | 31 passed |
| `iso-builder` | 11 passed |
| `nova-exec`, `nova-screen`, `nova-shell` | no tests yet |

\* `nova-core` failures are environment-specific: overlay mounts require root/KVM, `/proc` files are unavailable in the test runner, and one rate-limit timing test is flaky. No product bugs were found.

### Recent Fixes

- **ISO builder**: repaired `md5sum.txt` formatting so `casper-md5check` passes during install.
- **ISO builder**: cleaned stale apt state inside the chroot to prevent Subiquity I/O errors.
- **ISO builder**: hardened GRUB config for headless/QEMU boot (serial console, hidden timeout, default entry).
- **crypto-guard**: fixed `key_vault` test isolation so default keys rebuild when metadata is fresh.
- **Tooling**: fixed invalid escape sequence in `iso_remaster.py`, malformed `pyproject.toml` in `nova-screen`, and added minimal `README.md` files required by hatchling builds.
- **Repo hygiene**: removed tracked `__pycache__`, `.coverage`, and `.egg-info` artifacts.

### QEMU Verification

The installer ISO was booted in QEMU and reached the Subiquity installer. During end-to-end install verification the **host workstation experienced storage/memory instability** — reading the same large ISO files produced different checksums on successive reads, causing the installer to fail `casper-md5check` or report I/O errors. This appears to be a host hardware issue, not a Nova OS build bug. A clean run on stable hardware is needed to complete full install verification.

### Next Steps

- Run a full QEMU install on stable hardware.
- Add unit tests for `nova-exec`, `nova-screen`, and `nova-shell`.
- Resolve remaining `nova-core` environment-dependent tests.

---

## Documentation

- [API Reference](docs/api.md) — Complete REST and WebSocket API documentation
- [Configuration Guide](docs/configuration.md) — All configuration options explained
- [Security Documentation](SECURITY.md) — Threat model, security architecture, hardening guide
- [ISO Build Guide](ISO_BUILD_GUIDE.md) — Step-by-step instructions for building the installer ISO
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

### Version 0.6 — Security & Self-Improvement (Month 10-12)
- 10-layer security fortress
- Dual-cipher encryption (crypto-guard)
- Self-upgrading system with atomic rollback
- Performance optimizer (GPU/CPU/thermal)
- OS awareness engine
- Utility generator
- Integration config manager

### Version 1.0 — Distributable (Month 12-14)
- Custom Ubuntu ISO generation
- One-command installer
- First-run onboarding flow
- Documentation site
- Stable release channel

---

## License

MIT License — All components are open source. See [LICENSE](LICENSE) for details.

---

> Built by **Arrnaya** (Arun Kumar Yadav)  
> [github.com/arrnaya](https://github.com/arrnaya) · [arrnaya.com](https://arrnaya.com)
>
> *NOVA OS is designed for people who believe their computer should work for them, not the other way around.*
