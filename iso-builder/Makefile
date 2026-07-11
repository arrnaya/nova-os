# NOVA OS — ISO Builder Makefile
# Build targets for creating the NOVA OS installer ISO.

.PHONY: all clean validate build flash help

# Defaults
OUTPUT_ISO ?= nova-os-installer.iso
WORK_DIR ?= ./work
CACHE_DIR ?= ./cache
NETWORK_CONFIG ?=
PYTHON := python3

# ─── Help ──────────────────────────────────────────────────────────────────────

help: ## Show this help message
	@echo "NOVA OS — ISO Builder"
	@echo "====================="
	@echo ""
	@echo "Targets:"
	@echo "  make build           — Build the NOVA OS installer ISO"
	@echo "  make validate        — Validate autoinstall configuration"
	@echo "  make clean           — Remove build artifacts and work directory"
	@echo "  make flash DEVICE=/dev/sdX — Flash ISO to USB device"
	@echo "  make all             — Validate then build"
	@echo ""
	@echo "Variables:"
	@echo "  OUTPUT_ISO=path      — Output ISO path (default: nova-os-installer.iso)"
	@echo "  NETWORK_CONFIG=path  — Custom network-config YAML"
	@echo "  SKIP_DOWNLOAD=1      — Re-use cached Ubuntu ISO"
	@echo ""

# ─── Validation ────────────────────────────────────────────────────────────────

validate: ## Validate autoinstall YAML, user-data, meta-data
	@echo "→ Validating configuration..."
	$(PYTHON) validate-config.py . --strict
	@echo "✓ Configuration valid"

# ─── Build ─────────────────────────────────────────────────────────────────────

build: ## Build the NOVA OS installer ISO
	@echo "→ Building NOVA OS installer ISO..."
	@echo "  Output: $(OUTPUT_ISO)"
	@echo "  Work dir: $(WORK_DIR)"
	@echo "  Cache dir: $(CACHE_DIR)"
	$(PYTHON) build-iso.py \
		--output $(OUTPUT_ISO) \
		--work-dir $(WORK_DIR) \
		--cache-dir $(CACHE_DIR) \
		$(if $(NETWORK_CONFIG),--network-config $(NETWORK_CONFIG),) \
		$(if $(SKIP_DOWNLOAD),--skip-download,)
	@echo ""
	@echo "✓ Build complete: $(OUTPUT_ISO)"

all: validate build ## Validate configuration and build ISO

# ─── Clean ─────────────────────────────────────────────────────────────────────

clean: ## Remove work directory, caches, and build artifacts
	@echo "→ Cleaning build artifacts..."
	rm -rf $(WORK_DIR)
	rm -f $(OUTPUT_ISO)
	@echo "✓ Clean complete"

clean-all: clean ## Clean everything including downloaded ISO cache
	@echo "→ Removing cache directory..."
	rm -rf $(CACHE_DIR)
	@echo "✓ All artifacts removed"

# ─── Flash to USB ──────────────────────────────────────────────────────────────

flash: ## Flash the ISO to a USB device (requires DEVICE=/dev/sdX)
ifndef DEVICE
	$(error DEVICE is not set. Usage: make flash DEVICE=/dev/sdX)
endif
	@echo "WARNING: This will erase all data on $(DEVICE)"
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ] || exit 1
	@echo "→ Flashing $(OUTPUT_ISO) to $(DEVICE)..."
	sudo dd if=$(OUTPUT_ISO) of=$(DEVICE) bs=4M status=progress conv=fsync
	sync
	@echo "✓ Flash complete. Safe to remove $(DEVICE)."

# ─── VM Test ───────────────────────────────────────────────────────────────────

run-vm: ## Boot the ISO in QEMU for testing (requires qemu-system-x86_64)
	@echo "→ Starting QEMU VM with NOVA OS ISO..."
	qemu-system-x86_64 \
		-m 8192 \
		-smp 4 \
		-enable-kvm \
		-cdrom $(OUTPUT_ISO) \
		-nographic \
		-boot d \
		|| echo "QEMU failed. Ensure qemu-system-x86_64 and KVM are installed."
