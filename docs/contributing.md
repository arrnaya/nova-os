# Contributing to NOVA OS

> Thank you for your interest in making NOVA OS better. This guide covers how to contribute code, report issues, and follow our development standards.

---

## Table of Contents

1. [Code of Conduct](#code-of-conduct)
2. [Getting Started](#getting-started)
3. [Development Setup](#development-setup)
4. [Project Structure](#project-structure)
5. [Coding Standards](#coding-standards)
6. [Testing](#testing)
7. [Submitting Changes](#submitting-changes)
8. [Review Process](#review-process)
9. [Architecture Decisions](#architecture-decisions)
10. [Release Process](#release-process)

---

## Code of Conduct

Be respectful. Be constructive. Be precise.

NOVA OS is built for people who believe their computer should work for them. Every contribution should serve that goal. We do not accept features that compromise privacy, add unnecessary complexity, or degrade the local-first architecture.

---

## Getting Started

1. **Fork the repository** on GitHub
2. **Clone your fork** locally
3. **Create a branch** for your feature or fix
4. **Make your changes** following our standards
5. **Run tests** and ensure they pass
6. **Submit a pull request** with a clear description

```bash
# Fork on GitHub, then:
git clone https://github.com/YOUR_USERNAME/nova-os.git
cd nova-os
git checkout -b feature/your-feature-name
```

---

## Development Setup

### Prerequisites

- Ubuntu 24.04 LTS (or compatible)
- Python 3.12+
- NVIDIA GPU with CUDA 12.4+
- Git

### Install Development Dependencies

```bash
# Install base packages and Ollama
make install

# Install development tools
pip install ruff pytest pytest-asyncio httpx

# Pull required models (takes 1-2 hours)
make pull-models
```

### Start in Development Mode

```bash
# Start nova-core in foreground (auto-reloads on code changes)
make dev

# In another terminal, start other services
systemctl --user start nova-voice nova-screen nova-exec
```

---

## Project Structure

```
nova-os/
├── nova-core/              # Intelligence core service
│   ├── src/nova_core/
│   │   ├── main.py         # FastAPI entry point
│   │   ├── config.py       # Pydantic settings
│   │   ├── router/         # API route handlers
│   │   ├── intelligence/   # LangGraph planner, agents, router, safety
│   │   ├── memory/         # World model, vector store, embedder
│   │   ├── context/        # Screen, files, clipboard, calendar
│   │   ├── models/         # Ollama and Claude clients
│   │   └── security/       # Encryption, audit, consent
│   └── tests/
├── nova-voice/             # Voice pipeline
│   ├── src/nova_voice/
│   │   ├── main.py         # Voice pipeline entry point
│   │   ├── wake_word.py    # Porcupine wake word detection
│   │   ├── stt.py          # Whisper speech-to-text
│   │   └── tts.py          # Kokoro text-to-speech
│   └── tests/
├── nova-screen/            # Screen perception
│   ├── src/nova_screen/
│   │   ├── main.py         # Screen capture daemon
│   │   ├── capture.py      # grim/scrot capture
│   │   └── vision.py       # LLaVA vision analysis
│   └── tests/
├── nova-exec/              # Execution layer
│   ├── src/nova_exec/
│   │   ├── main.py         # FastAPI execution service
│   │   ├── computer.py     # xdotool + AT-SPI control
│   │   ├── browser.py      # Playwright browser automation
│   │   ├── filesystem.py   # File operations
│   │   ├── code.py         # Sandboxed code execution
│   │   └── comms.py        # Email/messaging stubs
│   └── tests/
├── nova-shell/             # UI layer
│   ├── src/
│   │   ├── main.py         # GTK4 application entry point
│   │   ├── command_palette.py
│   │   ├── ambient_sidebar.py
│   │   ├── activity_feed.py
│   │   └── workspace_manager.py
│   └── assets/
├── config/                 # Configuration files
│   ├── nova.toml
│   ├── hyprland.conf
│   ├── systemd/
│   └── ollama/
├── scripts/                # Installation scripts
│   ├── install-base.sh
│   ├── install-nvidia.sh
│   ├── install-ollama.sh
│   ├── install-hyprland.sh
│   └── setup-nova.sh
└── docs/                   # Documentation
    ├── api.md
    ├── configuration.md
    └── contributing.md
```

**Service Boundaries:** Each service is an independent Python package. Do not import across service boundaries except through the defined APIs (HTTP/WebSocket).

---

## Coding Standards

### Python Standards

- **Python 3.12+** required
- **Type hints** on all public functions, classes, and method signatures
- **Docstrings** on all public functions and classes (Google style)
- **Async I/O** for all network and disk I/O operations
- **Pydantic** for data validation and configuration
- **FastAPI** for HTTP services

```python
from typing import Optional, List, Dict
from pydantic import BaseModel
import asyncio

class IntentRequest(BaseModel):
    """Request model for intent submission.

    Attributes:
        text: The natural language intent from the user.
        source: Origin of the intent (voice, text, or shell).
        context_override: Optional context overrides for this request.
    """
    text: str
    source: str = "text"
    context_override: Optional[Dict] = None

async def handle_intent(request: IntentRequest) -> dict:
    """Process a user intent and return actions + response.

    Args:
        request: The intent request containing user text and metadata.

    Returns:
        A dictionary with response text, actions taken, and confirmation status.
    """
    # Implementation here
    pass
```

### Formatting and Linting

We use **ruff** for formatting and linting:

```bash
# Format all code
make format

# Run linter
make lint

# Check specific file
ruff check nova-core/src/nova_core/main.py
ruff format nova-core/src/nova_core/main.py
```

### Import Order

```python
# 1. Standard library
import asyncio
from pathlib import Path
from typing import Optional

# 2. Third-party
import httpx
from pydantic import BaseModel
from fastapi import FastAPI

# 3. Local / service imports
from .config import settings
from .intelligence.planner import TaskPlanner
```

### Git Commit Messages

Follow conventional commits:

```
<type>(<scope>): <subject>

<body>

<footer>
```

| Type | Use for |
|---|---|
| `feat` | New features |
| `fix` | Bug fixes |
| `docs` | Documentation changes |
| `style` | Formatting, no code change |
| `refactor` | Code restructuring |
| `test` | Adding or updating tests |
| `chore` | Build, deps, tooling |

Examples:

```
feat(nova-core): add streaming intent support
fix(nova-voice): reduce wake word false positives
docs: update API reference for /memory/forget
refactor(nova-shell): simplify command palette CSS
```

---

## Testing

### Test Structure

Tests are organized by service:

```
nova-core/tests/
├── __init__.py
├── test_router.py
├── test_planner.py
├── test_world_model.py
├── test_safety.py
└── test_security.py
```

### Writing Tests

Use `pytest` with `pytest-asyncio` for async tests:

```python
import pytest
import httpx

@pytest.mark.asyncio
async def test_intent_endpoint_returns_response():
    """Intent endpoint should return a non-empty response."""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "http://localhost:8765/intent",
            json={"text": "What time is it?", "source": "test"}
        )
    assert response.status_code == 200
    data = response.json()
    assert "response" in data
    assert len(data["response"]) > 0

@pytest.mark.asyncio
async def test_dangerous_intent_requires_confirmation():
    """Dangerous intents should trigger confirmation requirement."""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "http://localhost:8765/intent",
            json={"text": "Delete all files in Downloads", "source": "test"}
        )
    data = response.json()
    assert data["needs_confirmation"] is True
```

### Running Tests

```bash
# Run all tests
make test

# Run specific service tests
cd nova-core && python -m pytest tests/ -v

# Run with coverage
python -m pytest tests/ -v --cov=nova_core --cov-report=html

# Run specific test file
python -m pytest tests/test_router.py -v
```

### Integration Tests

Integration tests require all services to be running:

```bash
# Start all services
make start

# Run integration tests
python -m pytest tests/integration/ -v
```

---

## Submitting Changes

### Pull Request Checklist

Before submitting a PR:

- [ ] Code follows Python 3.12+ standards with type hints
- [ ] All public functions have docstrings
- [ ] Tests added or updated for new functionality
- [ ] All tests pass (`make test`)
- [ ] Code is formatted (`make format`)
- [ ] Linting passes (`make lint`)
- [ ] No `pass`, `TODO`, or stub code in final submission
- [ ] Documentation updated if APIs or config changed
- [ ] Commit messages follow conventional commits

### PR Description Template

```markdown
## Summary
Brief description of what this PR does.

## Changes
- List specific changes made
- Include file paths for significant changes

## Testing
- How you tested this
- Any manual testing steps

## Screenshots / Logs
If applicable, add screenshots or log output.

## Related Issues
Fixes #123
```

---

## Review Process

1. **Automated checks** must pass (tests, linting)
2. **At least one maintainer** review is required
3. **Architecture alignment** — changes must fit the local-first, privacy-by-design philosophy
4. **Performance impact** — changes to the planner or context engine must not significantly increase latency
5. **Security review** — any changes to execution, encryption, or consent layers require security review

---

## Architecture Decisions

### Local-First is Non-Negotiable

NOVA OS is designed to work entirely offline. Any feature that requires cloud connectivity must:
- Be opt-in (default to off)
- Have explicit user consent
- Provide clear value that local models cannot achieve
- Not be on the critical path for basic functionality

### Privacy by Design

- All user data is encrypted at rest by default
- Audit logs are immutable and user-accessible
- Screen captures are analyzed and immediately deleted (not stored)
- Cloud APIs only receive data the user has explicitly consented to share

### Service Boundaries

Services communicate through well-defined APIs. Do not:
- Import modules from other services directly
- Share databases between services
- Assume another service is running synchronously

Instead, use HTTP/WebSocket APIs with defined payload contracts.

### Model Selection Philosophy

Use the smallest model that can reliably handle the task. This minimizes latency and GPU usage:

| Task Complexity | Model | Latency Target |
|---|---|---|
| Simple command | 3B | <100ms |
| Conversation | 70B | <2s |
| Code | 32B coder | <3s |
| Complex reasoning | Claude API | <5s |

---

## Release Process

NOVA OS uses semantic versioning: `MAJOR.MINOR.PATCH`

| Version | Description |
|---|---|
| `0.1.x` | Voice foundation — basic voice, intent, command palette |
| `0.2.x` | Eyes open — screen perception, clipboard, file tracking |
| `0.3.x` | Hands on — execution layer, browser, code sandbox |
| `0.4.x` | Memory — vector store, world model, proactive suggestions |
| `0.5.x` | Full shell — Hyprland integration, ambient UI |
| `1.0.x` | Distributable — ISO, installer, onboarding |

### Release Checklist

1. Update version in `nova-core/src/nova_core/__init__.py`
2. Update `CHANGELOG.md`
3. Run full test suite: `make test`
4. Tag release: `git tag v0.1.0`
5. Push tag: `git push origin v0.1.0`
6. Create GitHub release with notes

---

## Questions?

- Open a [GitHub Discussion](https://github.com/arrnaya/nova-os/discussions) for questions
- Open a [GitHub Issue](https://github.com/arrnaya/nova-os/issues) for bugs or feature requests
- Check existing issues before creating new ones

---

*Thank you for contributing to NOVA OS. Every line of code brings us closer to a computer that truly works for its user.*

---

*For API details, see [API Reference](api.md). For configuration details, see [Configuration Guide](configuration.md).*
