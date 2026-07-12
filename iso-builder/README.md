# NOVA OS — ISO Builder & USB Flash Toolkit

This directory contains everything needed to create a **bootable NOVA OS installer ISO** from Ubuntu 26.04 LTS and flash it to a USB drive.

## Two Build Approaches

| Approach | Time | ISO Size | Description |
|---|---|---|---|
| **A. Autoinstall Remaster** (recommended) | ~15 min | ~6 GB | Injects autoinstall config into Ubuntu Desktop ISO. NOVA is installed on first boot. |
| **B. Full Chroot Remaster** | ~60 min | ~10 GB | Customizes Ubuntu live filesystem directly. Everything pre-installed. |

---

## Approach A: Autoinstall Remaster (Recommended)

This is the fastest and most reliable method. The ISO contains:
- Ubuntu 26.04 Desktop base
- NOVA autoinstall configuration (`user-data` + `meta-data`)
- NOVA source code payload (`nova-payload/`)
- Modified GRUB menu with "Install NOVA OS" entries

After install, on **first boot**, the system:
1. Installs NVIDIA drivers 570 + CUDA 12.4
2. Installs Ollama and configures it for GPU
3. Installs Hyprland + greetd display manager
4. Installs all NOVA Python services
5. Enables systemd services
6. On **second boot**, pulls AI models (~80 GB) in the background

### Prerequisites

```bash
sudo apt install -y xorriso isolinux grub-pc-bin mtools curl
```

### Build Steps

```bash
cd iso-builder

# Step 1: Build the ISO
python3 build-iso.py --output nova-os-installer.iso

# Or with options:
python3 build-iso.py \
  --output nova-os-installer.iso \
  --work-dir ./work \
  --cache-dir ./cache \
  --skip-download          # Re-use cached Ubuntu ISO
```

### What `build-iso.py` Does

1. **Download** — Fetches Ubuntu 26.04 Server ISO from `releases.ubuntu.com`
2. **Extract** — Unpacks ISO contents with `xorriso -osirrox`
3. **Inject nocloud** — Copies `user-data`, `meta-data`, `network-config` to `/nocloud/`
4. **Inject payload** — Copies NOVA source tree to `/nova-payload/`
5. **Modify GRUB** — Adds "Install NOVA OS (autoinstall)" menu entries
6. **Repack** — Rebuilds bootable ISO with `xorriso -as mkisofs`

### Flash to USB

```bash
# Option 1: Python tool (recommended — has safety checks)
sudo python3 flash-usb.py --iso nova-os-installer.iso --device /dev/sdX --verify

# Option 2: Bash tool
sudo ./flash-usb.sh --iso nova-os-installer.iso --device /dev/sdX --verify

# Option 3: Manual dd (experts only)
sudo dd if=nova-os-installer.iso of=/dev/sdX bs=4M status=progress && sync
```

**Safety features of `flash-usb.py`:**
- Detects and refuses to flash system disks (`/`, `/boot`, `/home`)
- Lists removable devices with `lsblk` before flashing
- Requires typing the full device path to confirm
- Verifies flash integrity with SHA-256 comparison
- Unmounts partitions automatically before writing

### List USB Devices

```bash
sudo python3 flash-usb.py --list
# or
sudo ./flash-usb.sh --list
```

---

## Approach B: Full Chroot Remaster

For a fully pre-configured live ISO where everything is installed *inside* the ISO itself (not on first boot).

```bash
python3 iso_remaster.py \
  --base-iso ubuntu-26.04-desktop-amd64.iso \
  --output nova-os-live.iso \
  --version 1.0.0
```

This uses the 6-stage pipeline: validate → extract → customize (chroot) → brand → repack → verify.

**Requirements:** 50 GB disk, 16 GB RAM, root privileges.

---

## Configuration Files

| File | Purpose |
|---|---|
| `autoinstall.yaml` | Subiquity v2 autoinstall schema (disk, packages, identity) |
| `user-data` | cloud-init user-data with embedded autoinstall + first-boot commands |
| `meta-data` | cloud-init meta-data (instance-id, hostname) |
| `network-config` | cloud-init v2 network config (DHCP default) |
| `config/grub.cfg` | GRUB bootloader template with NOVA branding |

### User Account

- **Username:** `nova`
- **Password:** `nova` (change on first login: `passwd`)
- **Hostname:** `nova-os`

### Installed Packages (65 total)

- **Kernel:** `linux-generic-hwe-26.04`, headers
- **Build:** `build-essential`, `git`, `curl`, `cmake`, `pkg-config`
- **Python:** `python3.12`, `venv`, `dev`, `pip`
- **GPU:** `nvidia-driver-570`, `nvidia-cuda-toolkit`
- **Audio:** `pipewire`, `wireplumber`, `pavucontrol`
- **UI:** `libgtk-4-dev`, `libadwaita-1-dev`, `greetd`
- **Desktop:** `xdotool`, `grim`, `slurp`, `wl-clipboard`
- **Fonts:** `fonts-inter`, `fonts-jetbrains-mono`
- **Tools:** `vim`, `htop`, `tmux`, `openssh-server`

---

## First-Boot Installation Flow

```
Boot from USB
    ↓
GRUB: Select "Install NOVA OS (autoinstall)"
    ↓
Subiquity autopartitions disk, installs Ubuntu 26.04 + packages
    ↓
late-commands: copies nova-payload to /opt/nova/
    ↓
Reboot
    ↓
First boot: cloud-init runs nova-firstboot → nova-installer.sh
    ├─ Step 1: System update
    ├─ Step 2: NVIDIA 570 + CUDA 12.4
    ├─ Step 3: Python tooling (uv, pipx)
    ├─ Step 4: Ollama installation
    ├─ Step 5: Hyprland + greetd
    ├─ Step 6: NOVA services + systemd units
    └─ Step 7: Verification
    ↓
Second boot: nova-model-pull.service downloads AI models (~80 GB)
    ↓
Login → Hyprland launches → "Hey Nova" is ready
```

---

## Hardware Requirements

| Component | Minimum | Recommended |
|---|---|---|
| CPU | x86_64 dual-core 2 GHz | Ryzen 5000 series (16 cores) |
| RAM | 8 GB | 64 GB |
| GPU | None (CPU mode) | NVIDIA RTX 5080 (16 GB VRAM) |
| Disk | 128 GB SSD | 1 TB NVMe |
| USB | 8 GB for installer | 16 GB USB 3.0 |

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `xorriso: not found` | `sudo apt install xorriso` |
| ISO download fails | Check internet, or use `--skip-download` with cached ISO |
| USB not detected | Run `sudo python3 flash-usb.py --list` |
| "Device is smaller than ISO" | Use a larger USB drive (minimum 8 GB) |
| Verification fails | Re-flash with `--verify` or try a different USB drive |
| First boot hangs | Check GPU: NVIDIA required for full experience. CPU mode works but is slow. |
| Ollama won't start | Check `nvidia-smi`. Run `sudo systemctl status ollama` |
| Models won't download | Ensure internet connection. Run `sudo journalctl -u nova-model-pull -f` |

---

## File Reference

```
iso-builder/
├── build-iso.py              # Main ISO builder (autoinstall approach)
├── flash-usb.py              # Safe USB flash tool (Python)
├── flash-usb.sh              # Safe USB flash tool (Bash)
├── iso_remaster.py           # Full chroot remaster (alternative)
├── validate-config.py        # Config validation
├── autoinstall.yaml          # Subiquity autoinstall config
├── user-data                 # cloud-init user-data
├── meta-data                 # cloud-init meta-data
├── network-config            # cloud-init network config
├── Makefile                  # Build automation
├── Dockerfile                # Reproducible Docker build
├── README.md                 # This file
├── config/
│   └── grub.cfg              # GRUB template
├── scripts/
│   ├── 01-extract-iso.sh     # ISO extraction
│   ├── 02-chroot-install.sh  # Chroot customization
│   ├── 03-repack-iso.sh      # ISO repacking
│   ├── nova-installer.sh     # First-boot NOVA installer
│   ├── nova-firstboot        # cloud-init first-boot wrapper
│   └── nova-model-pull       # Background model downloader
└── tests/
    └── test_iso_remaster.py  # Unit tests
```

---

## License

MIT — See parent repository.
