# NOVA OS — ISO Build Guide

> **Build a bootable NOVA OS installer ISO from Ubuntu 26.04 LTS**
>
> This guide walks you through building the NOVA OS installer ISO on a Linux machine, flashing it to USB with BalenaEtcher, and installing it on your target hardware.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Step-by-Step Build](#2-step-by-step-build)
3. [Flashing the ISO to USB (BalenaEtcher)](#3-flashing-the-iso-to-usb-balenaetcher)
4. [Verifying the ISO](#4-verifying-the-iso)
5. [Booting and Installing](#5-booting-and-installing)
6. [Post-Install First Boot](#6-post-install-first-boot)
7. [Troubleshooting](#7-troubleshooting)

---

## 1. Prerequisites

### Build Machine Requirements

You need a **Linux machine** (physical or VM) to build the ISO. The build process modifies filesystem images and requires root privileges for chroot operations.

| Requirement | Minimum | Recommended |
|---|---|---|
| **OS** | Ubuntu 22.04 LTS | Ubuntu 24.04/26.04 LTS |
| **CPU** | 4 cores | 8+ cores |
| **RAM** | 8 GB | 16 GB |
| **Storage** | 50 GB free | 100 GB free (SSD recommended) |
| **Internet** | Required | Broadband (downloads ~3 GB) |
| **Root access** | Required | Required |

### Required Packages

Install these packages on your build machine:

```bash
sudo apt update
sudo apt install -y \
    build-essential \
    git \
    curl \
    wget \
    xorriso \
    isolinux \
    grub-pc-bin \
    mtools \
    squashfs-tools \
    python3 \
    python3-pip \
    qemu-utils
```

### Optional Tools

```bash
# For faster builds with caching
sudo apt install -y ccache

# For testing the ISO in a VM
sudo apt install -y qemu-system-x86

# For creating bootable USB (alternative to BalenaEtcher)
sudo apt install -y ddrescue
```

### Clone the Repository

```bash
git clone https://github.com/arrnaya/nova-os.git
cd nova-os
```

---

## 2. Step-by-Step Build

### Option A: Quick Build (Recommended)

The Python build script automates the entire process:

```bash
cd iso-builder

# Build with defaults (outputs: nova-os-installer.iso)
python3 build-iso.py

# Or with custom options
python3 build-iso.py \
    --output ./nova-os-custom.iso \
    --work-dir ./work \
    --cache-dir ./cache
```

**What the script does:**
1. Downloads Ubuntu 26.04 LTS Server ISO (~2.5 GB)
2. Verifies SHA-256 checksum
3. Extracts ISO contents
4. Injects nocloud autoinstall configuration
5. Packages the NOVA OS source tree as `/nova-payload`
6. Modifies GRUB with NOVA OS boot entries
7. Repacks into a bootable ISO

### Option B: Manual Build (Advanced)

If you need fine-grained control, use the shell scripts:

#### Step 1: Download Ubuntu Base ISO

```bash
cd iso-builder
mkdir -p cache

# Download Ubuntu 26.04 Server ISO
wget -P cache \
    https://releases.ubuntu.com/26.04/ubuntu-26.04-live-server-amd64.iso

# Verify checksum
wget -qO- https://releases.ubuntu.com/26.04/SHA256SUMS | grep "ubuntu-26.04-live-server-amd64.iso" | sha256sum -c -
```

#### Step 2: Extract ISO

```bash
./scripts/01-extract-iso.sh \
    cache/ubuntu-26.04-live-server-amd64.iso \
    /tmp/nova-iso-build/iso
```

This creates:
- `/tmp/nova-iso-build/iso` — ISO root files
- `/tmp/nova-iso-build/squashfs` — Extracted live filesystem

#### Step 3: Customize in Chroot

```bash
sudo ./scripts/02-chroot-install.sh \
    /tmp/nova-iso-build/squashfs \
    1.0.0
```

This installs inside the chroot:
- NVIDIA drivers 570 + CUDA 12.4
- Hyprland + Wayland compositor
- Python 3.13 + uv package manager
- PipeWire audio stack
- All NOVA OS runtime dependencies
- First-run onboarding script

#### Step 4: Repack ISO

```bash
./scripts/03-repack-iso.sh \
    /tmp/nova-iso-build/iso \
    /tmp/nova-iso-build/squashfs \
    ./nova-os-installer.iso
```

### Build Output

After a successful build, you will have:

```
iso-builder/
├── nova-os-installer.iso          # The bootable installer ISO
├── nova-os-installer.iso.sha256   # SHA-256 checksum
├── work/                          # Working directory (can be deleted)
└── cache/                         # Cached Ubuntu ISO (reusable)
```

**ISO size**: ~4-6 GB (depends on payload size)
**Build time**: 15-45 minutes (depends on internet speed and CPU)

---

## 3. Flashing the ISO to USB (BalenaEtcher)

### Why BalenaEtcher?

BalenaEtcher is the **recommended** tool for creating bootable USB drives because:
- Validates the image after flashing (catches corrupted writes)
- Simple, cross-platform UI
- No risk of writing to the wrong disk
- Works with modern ISO formats (including hybrid ISOs)

### Prerequisites

- BalenaEtcher installed on your machine
  - **macOS**: Download from [balena.io/etcher](https://www.balena.io/etcher) or use `brew install --cask balenaetcher`
  - **Linux**: Download AppImage or use `sudo apt install balena-etcher-electron`
  - **Windows**: Download from [balena.io/etcher](https://www.balena.io/etcher)
- A USB drive with **at least 8 GB** capacity
- The `nova-os-installer.iso` file from the build step

### Flashing Steps

1. **Insert your USB drive** into the computer
   > ⚠️ **WARNING**: All data on the USB drive will be erased!

2. **Open BalenaEtcher**

3. **Select Flash from File**
   - Click **"Flash from file"**
   - Navigate to your `nova-os-installer.iso`
   - Click **"Open"**

4. **Select Target**
   - Click **"Select target"**
   - Choose your USB drive from the list
   - **Double-check** you selected the correct drive!
   - Click **"Select"**

5. **Flash**
   - Click **"Flash!"**
   - Enter your password if prompted (BalenaEtcher needs raw disk access)
   - Wait for the process to complete:
     - Flashing: ~5-15 minutes (depends on USB speed)
     - Validating: ~2-5 minutes

6. **Complete**
   - When you see **"Flash Complete!"**, safely eject the USB drive
   - The drive is now bootable and ready for installation

### Alternative: Command Line (dd)

If you prefer the command line:

```bash
# Identify your USB device (BE CAREFUL!)
lsblk

# Example: /dev/sdX (replace X with your actual device letter)
# DO NOT use /dev/sda (that's usually your main drive!)

# Flash the ISO
sudo dd if=nova-os-installer.iso of=/dev/sdX bs=4M status=progress conv=fsync

# Verify
sudo sync
```

---

## 4. Verifying the ISO

### Before Flashing

Verify the ISO file integrity on your build machine:

```bash
cd iso-builder

# Check SHA-256 checksum
sha256sum -c nova-os-installer.iso.sha256

# Should output: nova-os-installer.iso: OK
```

### After Flashing

Verify the USB drive was written correctly:

```bash
# On Linux: compare ISO checksum with USB checksum
sudo dd if=/dev/sdX bs=4M count=$(($(stat -c%s nova-os-installer.iso) / 4194304 + 1)) | sha256sum
# Compare this with the ISO's SHA-256
```

### Boot Verification

When you boot from the USB:
1. You should see a **GRUB menu** with NOVA OS entries
2. Select **"Install NOVA OS (autoinstall)"**
3. If the installer loads without errors, the ISO is valid

---

## 5. Booting and Installing

### Target Machine Requirements

| Component | Minimum | Recommended |
|---|---|---|
| GPU | NVIDIA RTX 3090 (24 GB) | NVIDIA RTX 5080 (16 GB) |
| RAM | 32 GB | 64 GB |
| CPU | 8 cores | 16 cores |
| Storage | 100 GB SSD | 200 GB NVMe |
| USB port | USB 3.0 | USB 3.1+ |

### BIOS/UEFI Configuration

Before installing, configure your target machine:

1. **Disable Secure Boot** (required for NVIDIA drivers)
   - Enter BIOS/UEFI setup (usually F2, F10, F12, or Del during boot)
   - Find "Secure Boot" under Boot or Security tab
   - Set to **Disabled**

2. **Enable Above 4G Decoding** (for large GPU memory)
   - Find "Above 4G Decoding" in PCI settings
   - Set to **Enabled**

3. **Set Boot Priority**
   - Set USB drive as first boot device
   - Or use boot menu (usually F12) to select USB

4. **Save and Exit**

### Installation Process

1. **Insert the USB drive** into the target machine

2. **Power on** and select USB boot

3. **Select "Install NOVA OS (autoinstall)"** from the GRUB menu
   - The installer uses Ubuntu's autoinstall (nocloud) configuration
   - No manual partitioning or configuration needed

4. **Wait for installation**
   - Disk partitioning: ~1-2 minutes
   - Base system installation: ~5-10 minutes
   - Package installation: ~10-20 minutes
   - Total: ~20-40 minutes

5. **Remove USB and reboot** when prompted

### What the Installer Does

The autoinstaller automatically:
- Partitions the disk with LVM + LUKS encryption (optional)
- Installs Ubuntu 26.04 LTS minimal
- Installs NVIDIA drivers 570 + CUDA 12.4
- Installs Hyprland, Wayland, PipeWire
- Creates the `nova` user
- Copies NOVA OS payload to `/opt/nova/`
- Enables greetd display manager
- Configures systemd services

---

## 6. Post-Install First Boot

### First Login

1. **Boot into NOVA OS**
   - You should see the greetd login screen
   - Login with username: `nova` (password set during autoinstall)

2. **First-Run Script Executes Automatically**
   - The `nova-first-run` service runs on first graphical login
   - It performs:
     - User group setup (render, video, audio)
     - Ollama installation
     - NOVA service installation (`pip install -e` for each module)
     - PipeWire user service enablement

3. **AI Model Downloads**
   - Models download in the **background** after first boot
   - This takes **~2-6 hours** depending on internet speed (~80 GB total)
   - You can use the system while models download

   Monitor progress:
   ```bash
   watch -n 5 ollama list
   ```

### Verify Installation

```bash
# Check GPU
nvidia-smi

# Check Ollama
curl http://localhost:11434/api/tags

# Check NOVA core
curl http://localhost:8765/health

# Check all services
systemctl --user status nova-core nova-voice nova-screen nova-exec nova-performance nova-utility

# Check security fortress status
python3 -c "
import asyncio
from nova_core.security import SecurityFortress
async def main():
    f = SecurityFortress()
    await f.initialize()
    report = await f.full_system_scan()
    print(f'Security status: {report[\"overall_status\"]}')
    await f.shutdown()
asyncio.run(main())
"

# Check OS awareness
python3 -c "
import asyncio
from nova_core.os_awareness import SystemState
async def main():
    s = SystemState()
    await s.start()
    await asyncio.sleep(2)
    snap = s.latest_snapshot
    print(snap.summary)
    await s.stop()
asyncio.run(main())
"
```

### Configure Your Environment

```bash
# Copy default config
mkdir -p ~/.config/nova
cp /opt/nova/config/nova.toml ~/.config/nova/nova.toml

# Edit as needed
nano ~/.config/nova/nova.toml

# Set Anthropic API key (optional, for cloud fallback)
export ANTHROPIC_API_KEY="sk-ant-..."

# Or add to ~/.bashrc for persistence
echo 'export ANTHROPIC_API_KEY="sk-ant-..."' >> ~/.bashrc
```

### Start Using NOVA

1. **Voice**: Say "Hey Nova" (if microphone is connected)
2. **Command Palette**: Press `Super + Space`
3. **Text**: Use the ambient sidebar or any terminal:
   ```bash
   curl -X POST http://localhost:8765/intent \
     -H "Content-Type: application/json" \
     -d '{"text": "What can you do?", "source": "shell"}'
   ```

---

## 7. Troubleshooting

### Build Issues

#### "xorriso not found"
```bash
sudo apt install -y xorriso isolinux grub-pc-bin mtools
```

#### "SHA-256 checksum mismatch"
- The downloaded ISO may be corrupted. Delete `cache/ubuntu-26.04-live-server-amd64.iso` and re-run.
- Or use `--skip-checksum` to bypass (not recommended for production).

#### "No space left on device"
```bash
# Clean up
rm -rf iso-builder/work/*
df -h  # Check available space
# You need at least 20 GB free for the build process
```

#### ISO extraction fails with mount errors
```bash
# Try the xorriso fallback (build-iso.py does this automatically)
xorriso -osirrox on -indev cache/ubuntu-26.04-live-server-amd64.iso -extract / /tmp/nova-iso-extract
```

### Flashing Issues

#### BalenaEtcher "User did not grant permission"
- On Linux: Run BalenaEtcher with `sudo` or add your user to the `disk` group:
  ```bash
  sudo usermod -aG disk $USER
  # Log out and back in
  ```

#### "The image does not appear to contain a partition table"
- This is normal for hybrid ISOs. BalenaEtcher will still flash it correctly.
- Proceed with the flash.

### Boot Issues

#### "Secure Boot violation"
- **Disable Secure Boot** in BIOS/UEFI
- NOVA OS uses NVIDIA drivers that are not signed for Secure Boot

#### Black screen after selecting install
- Try the debug option: **"Install NOVA OS (autoinstall, debug shell)"**
- Check GPU compatibility (requires NVIDIA)
- Try adding `nomodeset` to kernel parameters

#### "No bootable device found"
- Ensure USB is inserted in a USB 2.0 or 3.0 port (not USB-C only)
- Check BIOS boot order
- Try disabling UEFI and using Legacy/CSM mode

### Installation Issues

#### Autoinstall fails / hangs
- Check network connection (installer needs internet for packages)
- Review logs: `cat /var/log/installer/autoinstall-user-data.log`
- Try manual installation using the standard Ubuntu Server ISO, then run `install.sh`

#### Disk partitioning errors
- Ensure the disk has no existing LVM volumes: `sudo lvdisplay`
- If re-installing, wipe the disk first:
  ```bash
  sudo wipefs -a /dev/nvme0n1  # BE CAREFUL — REPLACE WITH YOUR DISK
  ```

### Post-Install Issues

#### Ollama not found
```bash
# Install manually
curl -fsSL https://ollama.com/install.sh | sh

# Or check if first-run script completed
cat ~/.nova/.first-run-complete
# If missing, run: /usr/local/bin/nova-first-run
```

#### NOVA services not starting
```bash
# Check service status
systemctl --user status nova-core

# View logs
journalctl --user -u nova-core -n 50

# Check for port conflicts
ss -tulpn | grep 8765

# Restart all services
make restart  # from /opt/nova
```

#### "CUDA out of memory" errors
```bash
# Check GPU memory
nvidia-smi

# The performance optimizer should auto-unload models
# Manually unload if needed:
curl -X POST http://localhost:8769/optimize

# Or reduce model size in ollama:
ollama pull llama3.3:70b-instruct-q3_K_M  # Smaller quant
```

#### Poor voice recognition quality
- Check microphone input level: `pavucontrol`
- Ensure the correct mic is selected in `~/.config/nova/nova.toml`
- Try a different wake word or disable wake word and use push-to-talk

#### High CPU / fan noise
```bash
# Check what the performance optimizer is doing
curl http://localhost:8769/status | python3 -m json.tool

# Check for thermal throttling
sensors  # requires lm-sensors

# The optimizer will automatically reduce load if thermals are high
```

### Recovery

#### Rollback a failed update
```bash
# List available snapshots
python3 -c "
from nova_core.upgrade import UpgradeManager
m = UpgradeManager()
for s in m.list_snapshots():
    print(f'{s.snapshot_id}  {s.created_at}  {s.nova_version}')
"

# Rollback to a specific snapshot
python3 -c "
import asyncio
from nova_core.upgrade import UpgradeManager
async def main():
    m = UpgradeManager()
    result = await m.rollback_to_snapshot('pre-update-xxxxx')
    print(result.message)
asyncio.run(main())
"
```

#### Reset to factory defaults
```bash
# Stop all services
make stop

# Clear world model and vector memory
rm -rf ~/.nova/world.db ~/.nova/vectors/

# Re-run first-boot setup
rm ~/.nova/.first-run-complete
/usr/local/bin/nova-first-run
```

---

## Quick Reference

| Task | Command |
|---|---|
| Build ISO | `cd iso-builder && python3 build-iso.py` |
| Flash USB (CLI) | `sudo dd if=nova-os-installer.iso of=/dev/sdX bs=4M status=progress` |
| Verify ISO | `sha256sum -c nova-os-installer.iso.sha256` |
| Check GPU | `nvidia-smi` |
| Check services | `systemctl --user status nova-core` |
| View logs | `journalctl --user -u nova-core -f` |
| Run security scan | `python3 -c "from nova_core.security import SecurityFortress; ..."` |
| Trigger optimization | `curl -X POST http://localhost:8769/optimize` |
| Check system state | `curl http://localhost:8765/context` |

---

> **Need Help?**
>
> - [GitHub Issues](https://github.com/arrnaya/nova-os/issues)
> - [Discord Community](https://discord.gg/nova-os)
> - Email: support@arrnaya.com
>
> *Building the future of personal computing, one ISO at a time.*
