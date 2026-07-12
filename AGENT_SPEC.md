# NOVA OS — Agent Shared Contract

## Directory Layout
All work happens under `/Users/arrnaya/Documents/Kimi/Workspaces/nova-os/`.
Each service has its own subdirectory. Do not edit files outside your assigned scope.

## Cross-Service Interfaces

### nova-core Config (nova_core.config.settings)
All services read settings from `nova-core/src/nova_core/config.py`:
```python
class Settings:
    core_port: int = 8765           # FastAPI port
    voice_port: int = 8766          # WebSocket voice port
    screen_port: int = 8767         # Screen service port
    exec_port: int = 8768           # Execution service port
    ollama_host: str = "http://localhost:11434"
    porcupine_key: str = ""         # Picovoice access key
    anthropic_api_key: str = ""
    nova_home: Path = Path.home() / ".nova"
    debug: bool = False
```

### nova-core REST API Endpoints
- `POST /intent` — Submit natural language intent
- `GET /context` — Get current OS context snapshot
- `GET /health` — Health check
- `WS /ws/voice` — Voice pipeline WebSocket
- `WS /ws/shell` — Shell real-time updates

### Intent Payload
```json
{
  "text": "Send the Q3 report to Sarah",
  "source": "voice|text|shell",
  "context_override": {}
}
```

### Intent Response
```json
{
  "response": "I found the Q3 report...",
  "voice_response": "Found the report...",
  "actions": [{"type": "...", "description": "...", "success": true}],
  "needs_confirmation": false,
  "confirmation_message": ""
}
```

### Service Communication
- nova-voice → nova-core via WebSocket (`ws://localhost:8765/ws/voice`)
- nova-screen → nova-core via HTTP POST (`http://localhost:8765/context`)
- nova-shell → nova-core via HTTP (`http://localhost:8765/intent`)
- nova-core → ollama (`http://localhost:11434`)
- nova-core → Claude API (`https://api.anthropic.com`)
- nova-exec → OS tools (subprocess)

## Design System (NOVA OS Visual Identity)
- Background: `#0D0D10` (near-black, warm undertone)
- Primary accent: `#7F77DD` (soft violet-purple — "AI presence")
- Secondary: `#1D9E75` (teal — success, active)
- Warning/pending: `#EF9F27` (amber)
- Text primary: `#E8E6DE` (warm off-white)
- Text secondary: `#6B6960` (muted warm gray)
- Card surfaces: `#14141A` (slightly lighter than bg)
- Borders: `1px solid rgba(127, 119, 221, 0.15)`
- Typography: Inter or Geist for display, JetBrains Mono for AI/code

## Package Structure
Each service is an independent Python package with:
- `pyproject.toml` with proper dependencies
- `src/<package_name>/` layout
- `__init__.py` in every package directory

## Python Standards
- Python 3.12+
- Use `async`/`await` for all I/O-bound operations
- Use `pydantic` for data validation
- Use `FastAPI` for HTTP services
- Type hints everywhere
- Docstrings for all public functions/classes


## nova-performance Service

### nova-performance REST API Endpoints
- `GET /health` — Service health check
- `GET /status` — Current performance status (CPU, GPU, RAM, thermal)
- `GET /actions` — Recent optimization actions
- `GET /snapshots` — Recent performance snapshots
- `POST /optimize` — Manually trigger optimization cycle
- `POST /cache/trim` — Manually trigger cache trimming
- `POST /service/{name}/restart` — Restart a NOVA service
- `GET /services` — List all monitored services

### Service Communication
- nova-performance → nova-core via HTTP (`http://localhost:8765/health`)
- nova-performance → ollama (`http://localhost:11434/api/ps`)
- nova-performance → systemd (`systemctl --user`)

### Performance Settings (nova_performance.config.perf_settings)
All performance optimizer settings are loaded from `nova_performance.config`:
```python
class PerformanceSettings:
    service_port: int = 8769
    poll_interval_sec: float = 2.0
    enable_optimizer: bool = True
    dry_run: bool = False
    gpu_vram_warning_mb: int = 14336
    gpu_vram_critical_mb: int = 15360
    gpu_temp_warning_c: int = 78
    gpu_temp_critical_c: int = 85
    cpu_load_warning_pct: int = 85
    cpu_load_critical_pct: int = 95
    ram_warning_pct: int = 80
    ram_critical_pct: int = 92
    ram_min_free_mb: int = 4096
```
