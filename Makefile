# NOVA OS — Makefile
# Dev shortcuts for building, running, and managing NOVA OS services

.PHONY: install start stop restart test clean logs help

NOVA_HOME := /opt/nova
SERVICES := nova-core nova-voice nova-screen nova-exec nova-utility nova-performance nova-upgrade
PYTHON := python3.12

help: ## Show this help message
	@echo "NOVA OS — Development Commands"
	@echo "=============================="
	@echo ""
	@echo "  make install   — Install base dependencies, Ollama, and NOVA services"
	@echo "  make start     — Start all NOVA systemd services"
	@echo "  make stop      — Stop all NOVA systemd services"
	@echo "  make restart   — Restart all NOVA systemd services"
	@echo "  make test      — Run all test suites"
	@echo "  make clean     — Remove build artifacts, caches, and temp files"
	@echo "  make logs      — Stream logs from all NOVA services"
	@echo "  make status    — Check status of all NOVA services"
	@echo "  make dev       — Start nova-core in foreground dev mode"
	@echo "  make format    — Format all Python code with ruff"
	@echo "  make lint      — Lint all Python code with ruff"
	@echo ""

install: ## Install base dependencies, Ollama, and all NOVA services
	@echo "→ Installing NOVA OS..."
	bash scripts/install-base.sh
	bash scripts/install-nvidia.sh || echo "⚠ NVIDIA install skipped or failed"
	bash scripts/install-ollama.sh
	bash scripts/install-hyprland.sh || echo "⚠ Hyprland install skipped"
	bash scripts/setup-nova.sh
	@echo "✓ NOVA OS installation complete"

start: ## Start all NOVA systemd services
	@echo "→ Starting NOVA services..."
	systemctl --user start ollama 2>/dev/null || sudo systemctl start ollama
	@for svc in $(SERVICES); do \
		systemctl --user start $$svc 2>/dev/null || sudo systemctl start $$svc; \
	done
	@echo "✓ All services started"
	@echo "  Health check: curl http://localhost:8765/health"

stop: ## Stop all NOVA systemd services
	@echo "→ Stopping NOVA services..."
	@for svc in $(SERVICES); do \
		systemctl --user stop $$svc 2>/dev/null || sudo systemctl stop $$svc; \
	done
	@echo "✓ All services stopped"

restart: stop start ## Restart all NOVA services

test: ## Run all test suites across all services
	@echo "→ Running tests..."
	cd nova-core && $(PYTHON) -m pytest tests/ -v --tb=short 2>/dev/null || echo "⚠ nova-core tests failed or not found"
	cd nova-exec && $(PYTHON) -m pytest tests/ -v --tb=short 2>/dev/null || echo "⚠ nova-exec tests failed or not found"
	cd nova-voice && $(PYTHON) -m pytest tests/ -v --tb=short 2>/dev/null || echo "⚠ nova-voice tests failed or not found"
	cd nova-screen && $(PYTHON) -m pytest tests/ -v --tb=short 2>/dev/null || echo "⚠ nova-screen tests failed or not found"
	cd nova-utility && $(PYTHON) -m pytest tests/ -v --tb=short 2>/dev/null || echo "⚠ nova-utility tests failed or not found"
	cd nova-performance && $(PYTHON) -m pytest tests/ -v --tb=short 2>/dev/null || echo "⚠ nova-performance tests failed or not found"
	@echo "✓ Tests complete"

clean: ## Remove build artifacts, caches, and temporary files
	@echo "→ Cleaning build artifacts..."
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null
	find . -type f -name "*.pyc" -delete 2>/dev/null
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null
	find . -type f -name ".coverage" -delete 2>/dev/null
	rm -rf /tmp/nova_* 2>/dev/null
	@echo "✓ Clean complete"

logs: ## Stream logs from all NOVA services
	@echo "→ Streaming logs (Ctrl+C to exit)..."
	journalctl -u nova-core -u nova-voice -u nova-screen -u nova-exec -u nova-utility -u nova-performance -u nova-upgrade -f --no-hostname 2>/dev/null || \
		journalctl --user -u nova-core -u nova-voice -u nova-screen -u nova-exec -u nova-utility -u nova-performance -u nova-upgrade -f --no-hostname

status: ## Check status of all NOVA services
	@echo "=== NOVA Service Status ==="
	@for svc in ollama $(SERVICES); do \
		printf "%-15s" "$$svc:"; \
		if systemctl --user is-active $$svc >/dev/null 2>&1 || sudo systemctl is-active $$svc >/dev/null 2>&1; then \
			echo "running ✓"; \
		else \
			echo "stopped ✗"; \
		fi; \
	done

dev: ## Start nova-core in foreground dev mode
	@echo "→ Starting nova-core in dev mode..."
	cd nova-core && PYTHONPATH=src $(PYTHON) -m nova_core.main

format: ## Format all Python code with ruff
	@echo "→ Formatting code..."
	$(PYTHON) -m ruff format nova-core/src nova-exec/src nova-voice/src nova-screen/src nova-shell/src nova-utility/src nova-performance/src

lint: ## Lint all Python code with ruff
	@echo "→ Linting code..."
	$(PYTHON) -m ruff check nova-core/src nova-exec/src nova-voice/src nova-screen/src nova-shell/src nova-utility/src nova-performance/src

pull-models: ## Pull all required Ollama models
	@echo "→ Pulling AI models (this may take 1-2 hours)..."
	ollama pull llama3.3:70b-instruct-q4_K_M
	ollama pull llama3.2:3b-instruct-q8_0
	ollama pull qwen2.5-coder:32b-instruct-q4_K_M
	ollama pull llava:34b-v1.6-q4_K_M
	ollama pull nomic-embed-text
	@echo "✓ Models pulled"

update: ## Update all services and restart
	@echo "→ Updating NOVA services..."
	git pull
	for svc in nova-core nova-voice nova-screen nova-exec nova-shell nova-utility nova-performance; do \
		cd $$svc && pip install -e . --quiet && cd ..; \
	done
	make restart
	@echo "✓ Update complete"
