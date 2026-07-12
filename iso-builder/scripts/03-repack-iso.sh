#!/usr/bin/env bash
# 03-repack-iso.sh — Repack squashfs and build bootable NOVA OS ISO
# Usage: ./03-repack-iso.sh <iso-extract-dir> <squashfs-dir> <output-iso>
#
# Reads layout metadata written by 01-extract-iso.sh so it works with both
# legacy desktop ISOs and Ubuntu 26.04 Server ISOs.

set -euo pipefail

ISO_DIR="${1:-}"
SQUASHFS_DIR="${2:-}"
OUTPUT_ISO="${3:-}"
NOVA_VERSION="${NOVA_VERSION:-1.0.0}"
NOVA_ARCH="${NOVA_ARCH:-amd64}"
NOVA_INJECT_AUTOINSTALL="${NOVA_INJECT_AUTOINSTALL:-1}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
warn() { echo "[WARN] $*" >&2; }
fail() { echo "[ERROR] $*" >&2; exit 1; }

[[ -n "$ISO_DIR" && -n "$SQUASHFS_DIR" && -n "$OUTPUT_ISO" ]] || \
    fail "Usage: $0 <iso-dir> <squashfs-dir> <output-iso>"

[[ -d "$ISO_DIR" ]] || fail "ISO directory not found: $ISO_DIR"
[[ -d "$SQUASHFS_DIR" ]] || fail "Squashfs directory not found: $SQUASHFS_DIR"

command -v mksquashfs >/dev/null 2>&1 || fail "mksquashfs not installed"
command -v xorriso >/dev/null 2>&1 || fail "xorriso not installed"

# ─── Load Extraction Metadata ─────────────────────────────────────────────────

META_FILE="$ISO_DIR/.nova-iso-meta"
if [[ -f "$META_FILE" ]]; then
    # shellcheck source=/dev/null
    source "$META_FILE"
else
    log "No metadata file found; using legacy defaults"
    SQUASHFS_IMG="casper/filesystem.squashfs"
    SQUASHFS_MANIFEST="casper/filesystem.manifest"
    ELTORITO_IMG="boot/grub/eltorito.img"
    BOOT_CATALOG="boot/grub/boot.cat"
    EFI_IMG="EFI/boot/bootx64.efi"
fi

SQUASHFS_PATH="$ISO_DIR/$SQUASHFS_IMG"
MANIFEST="$ISO_DIR/$SQUASHFS_MANIFEST"

# ─── Inject NOVA Autoinstall & Payload ────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

inject_nova_config() {
    log "Injecting NOVA autoinstall configuration..."

    local nocloud_dir="$ISO_DIR/nocloud"
    mkdir -p "$nocloud_dir"

    [[ -f "$SCRIPT_DIR/../user-data" ]] && cp -a "$SCRIPT_DIR/../user-data" "$nocloud_dir/"
    [[ -f "$SCRIPT_DIR/../meta-data" ]] && cp -a "$SCRIPT_DIR/../meta-data" "$nocloud_dir/"
    [[ -f "$SCRIPT_DIR/../network-config" ]] && cp -a "$SCRIPT_DIR/../network-config" "$nocloud_dir/"

    log "Injecting NOVA payload..."
    local payload_dir="$ISO_DIR/nova-payload"
    mkdir -p "$payload_dir"

    local dirs=(config scripts nova-core nova-voice nova-exec nova-screen nova-shell nova-integration nova-performance nova-utility crypto-guard docs Makefile README.md AGENT_SPEC.md)
    local files=(install.sh)

    for d in "${dirs[@]}"; do
        if [[ -e "$PROJECT_ROOT/$d" ]]; then
            cp -a "$PROJECT_ROOT/$d" "$payload_dir/"
        fi
    done
    for f in "${files[@]}"; do
        if [[ -f "$PROJECT_ROOT/$f" ]]; then
            cp -a "$PROJECT_ROOT/$f" "$payload_dir/"
        fi
    done

    # Copy ISO-builder-specific runtime helpers (nova-firstboot, nova-model-pull,
    # nova-installer.sh) that live outside the project root.
    if [[ -d "$SCRIPT_DIR/../bin" ]]; then
        mkdir -p "$payload_dir/bin"
        cp -a "$SCRIPT_DIR/../bin/"* "$payload_dir/bin/"
    fi
    if [[ -f "$SCRIPT_DIR/nova-installer.sh" ]]; then
        mkdir -p "$payload_dir/scripts"
        cp -a "$SCRIPT_DIR/nova-installer.sh" "$payload_dir/scripts/"
    fi

    # Make shell scripts executable
    find "$payload_dir" -type f -name "*.sh" -exec chmod +x {} \; 2>/dev/null || true
    find "$payload_dir/bin" -type f -exec chmod +x {} \; 2>/dev/null || true
}

update_grub() {
    # Update GRUB
    local grub_cfg="$ISO_DIR/boot/grub/grub.cfg"
    [[ -f "$grub_cfg" ]] || fail "GRUB config not found: $grub_cfg"

    local nova_entries='
serial --unit=0 --speed=115200 --word=8 --parity=no --stop=1
terminal_input serial
terminal_output serial

menuentry "Install NOVA OS (autoinstall)" {
    set gfxpayload=keep
    linux   /casper/vmlinuz quiet autoinstall ds=nocloud\;s=/cdrom/nocloud/ console=ttyS0,115200n8 ---
    initrd  /casper/initrd
}

menuentry "Install NOVA OS (autoinstall, debug shell)" {
    set gfxpayload=keep
    linux   /casper/vmlinuz quiet autoinstall ds=nocloud\;s=/cdrom/nocloud/ console=ttyS0,115200n8 debug-initrd ---
    initrd  /casper/initrd
}
'

    # Insert before the first existing menuentry
    if grep -q "menuentry" "$grub_cfg"; then
        local tmp_grub
        tmp_grub="$(mktemp)"
        awk -v entries="$nova_entries" '
            /menuentry/ && !done {
                print entries
                done=1
            }
            { print }
        ' "$grub_cfg" > "$tmp_grub"
        mv "$tmp_grub" "$grub_cfg"
    else
        printf '%s\n' "$nova_entries" >> "$grub_cfg"
    fi

    log "GRUB updated with NOVA OS entries"
}

sanitize_grub() {
    local grub_cfg="$ISO_DIR/boot/grub/grub.cfg"
    [[ -f "$grub_cfg" ]] || return 0

    # Ubuntu 26.04 Server ships a stray `grub_platform` token in grub.cfg
    # (between the last menuentry and the EFI conditional). GRUB reports
    # "can't find command `grub_platform'" and refuses to auto-boot in some
    # BIOS/QEMU configurations, so remove it.
    sed -i '/^[[:space:]]*grub_platform[[:space:]]*$/d' "$grub_cfg"

    # Speed up automated installs / tests.
    sed -i 's/^set timeout=.*/set timeout=10/' "$grub_cfg"

    # Keep timeout short and auto-select the default entry for headless/QEMU
    # installs.  Do NOT force GRUB's terminal to serial: Ubuntu 26.04's GRUB
    # does not render its menu reliably on a serial-only terminal in QEMU
    # -nographic mode, which causes the boot to hang at a blank screen.  The
    # kernel still gets console=ttyS0 via the NOVA menuentry, so boot messages
    # and installer logs are captured on the serial port once Linux starts.
    NOVA_GRUB_HIDDEN_TIMEOUT="${NOVA_GRUB_HIDDEN_TIMEOUT:-1}"
    if ! grep -q "^set timeout_style=" "$grub_cfg"; then
        local tmp_grub
        tmp_grub="$(mktemp)"
        {
            if [[ "$NOVA_GRUB_HIDDEN_TIMEOUT" == "1" ]]; then
                echo "set timeout_style=hidden"
            fi
            echo "set timeout=5"
            echo "set default=0"
            echo ""
            cat "$grub_cfg"
        } > "$tmp_grub"
        mv "$tmp_grub" "$grub_cfg"
    fi

    log "GRUB sanitized"
}

if [[ "$NOVA_INJECT_AUTOINSTALL" == "1" ]]; then
    inject_nova_config
    if ! grep -q 'Install NOVA OS (autoinstall)' "$ISO_DIR/boot/grub/grub.cfg" 2>/dev/null; then
        update_grub
    fi
    sanitize_grub
fi

# ─── Rebuild Squashfs ─────────────────────────────────────────────────────────

NOVA_REBUILD_SQUASHFS="${NOVA_REBUILD_SQUASHFS:-1}"
if [[ "$NOVA_REBUILD_SQUASHFS" == "0" && -f "$SQUASHFS_PATH" ]]; then
    log "Skipping squashfs rebuild (NOVA_REBUILD_SQUASHFS=0 and $SQUASHFS_PATH exists)"
else
    log "Rebuilding squashfs ($SQUASHFS_IMG) with zstd compression..."
    # Rebuild as root so device nodes and special files in the live filesystem are
    # preserved. The generated file is chown'd back afterwards.
    # Limit mksquashfs parallelism to keep memory usage bounded (each thread
    # allocates compression buffers for the block queue).
    MKSQUASHFS_PROC_LIMIT="${MKSQUASHFS_PROC_LIMIT:-6}"
    if [[ "$EUID" -ne 0 ]]; then
        sudo mksquashfs "$SQUASHFS_DIR" "$SQUASHFS_PATH" \
            -comp zstd -Xcompression-level 15 \
            -processors "$MKSQUASHFS_PROC_LIMIT" \
            -noappend -wildcards \
            -e "boot/grub" -e "casper"
        sudo chown "$(id -u):$(id -g)" "$SQUASHFS_PATH"
    else
        mksquashfs "$SQUASHFS_DIR" "$SQUASHFS_PATH" \
            -comp zstd -Xcompression-level 15 \
            -processors "$MKSQUASHFS_PROC_LIMIT" \
            -noappend -wildcards \
            -e "boot/grub" -e "casper"
    fi
fi

# Remove the original squashfs backup created by 01-extract-iso.sh so it
# doesn't bloat the final ISO.
ORIG_BACKUP="$ISO_DIR/${SQUASHFS_IMG}.orig"
if [[ -f "$ORIG_BACKUP" ]]; then
    log "Removing original squashfs backup: $ORIG_BACKUP"
    rm -f "$ORIG_BACKUP"
fi

# ─── Regenerate Manifest ──────────────────────────────────────────────────────

log "Regenerating manifest ($SQUASHFS_MANIFEST)..."
if command -v chroot >/dev/null 2>&1 && {
    if [[ "$EUID" -ne 0 ]]; then
        sudo chroot "$SQUASHFS_DIR" dpkg-query -W --showformat='${Package} ${Version}\n' > "$MANIFEST" 2>/dev/null
    else
        chroot "$SQUASHFS_DIR" dpkg-query -W --showformat='${Package} ${Version}\n' > "$MANIFEST" 2>/dev/null
    fi
}; then
    :
else
    log "chroot manifest generation not available; using dpkg-query --admindir fallback"
    dpkg-query --admindir="$SQUASHFS_DIR/var/lib/dpkg" -W --showformat='${Package} ${Version}\n' > "$MANIFEST"
fi

# ─── Update Size Metadata ─────────────────────────────────────────────────────

SIZE_FILE="$ISO_DIR/${SQUASHFS_IMG%.squashfs}.size"
if [[ -f "$SIZE_FILE" ]]; then
    UNSQUASHED_SIZE="$(du -sb "$SQUASHFS_DIR" 2>/dev/null | cut -f1 || true)"
    if [[ -n "$UNSQUASHED_SIZE" ]]; then
        echo "$UNSQUASHED_SIZE" > "$SIZE_FILE"
        log "Updated size file: $SIZE_FILE"
    else
        warn "Could not compute unsquashed size; leaving $SIZE_FILE unchanged"
    fi
fi

INSTALL_SOURCES="$ISO_DIR/casper/install-sources.yaml"
if [[ -f "$INSTALL_SOURCES" ]] && command -v python3 >/dev/null 2>&1; then
    log "Updating install-sources.yaml..."
    python3 - "$INSTALL_SOURCES" "$SQUASHFS_IMG" "$SQUASHFS_DIR" <<'PY'
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit(0)

src_path = Path(sys.argv[1])
base_name = Path(sys.argv[2]).name
squashfs_dir = Path(sys.argv[3])

if not src_path.exists():
    sys.exit(0)

try:
    data = yaml.safe_load(src_path.read_text())
    unsquashed_size = sum(f.stat().st_size for f in squashfs_dir.rglob("*") if f.is_file())
    unsquashed_size = int(unsquashed_size * 1.05)
    for item in data.get("sources", []):
        if item.get("path") == base_name:
            item["size"] = unsquashed_size
    src_path.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False))
except PermissionError:
    print("Permission denied while updating install-sources.yaml; skipping", file=sys.stderr)
PY
fi

# ─── Update MD5 Sums ──────────────────────────────────────────────────────────

log "Updating md5sum.txt..."
cd "$ISO_DIR"
# Keep the standard md5sum output format (hash  ./path/to/file).  Stripping
# the leading './' breaks casper-md5check in the Ubuntu installer.
find . -type f -not -path './md5sum.txt' -not -path './boot.catalog' \
    -exec md5sum {} + 2>/dev/null > md5sum.txt || true
cd - >/dev/null

# ─── Build ISO ────────────────────────────────────────────────────────────────
#
# Ubuntu 26.04 Desktop ISOs use a complex boot record
# (El Torito + MBR protective-msdos-label grub2-mbr + GPT). Rebuilding from
# scratch with xorriso -as mkisofs loses that structure and the resulting ISO
# hangs at "Booting from DVD/CD..." in BIOS/SeaBIOS. We therefore overlay our
# changes onto the original ISO and replay the boot-image commands so the
# original boot record is preserved.

log "Building bootable ISO: $OUTPUT_ISO"
mkdir -p "$(dirname "$OUTPUT_ISO")"

BASE_ISO_NAME="${BASE_ISO_NAME:-}"
if [[ -z "$BASE_ISO_NAME" ]]; then
    fail "BASE_ISO_NAME not recorded in $META_FILE; cannot overlay without original ISO"
fi
ORIGINAL_ISO="$PROJECT_ROOT/iso-builder/cache/$BASE_ISO_NAME"
[[ -f "$ORIGINAL_ISO" ]] || fail "Original base ISO not found: $ORIGINAL_ISO"

# Preserve the original ISO volume id. Ubuntu 26.04 Desktop embeds a GRUB
# config in its boot image that searches for the ISO filesystem by this
# label (e.g. "Ubuntu 26.04 amd64"). Changing the volume id breaks that
# search, so GRUB falls back to the embedded config and boots the original
# Ubuntu desktop instead of our NOVA autoinstall menu.
VOLID="$(isoinfo -d -i "$ORIGINAL_ISO" 2>/dev/null | awk -F': ' '/^Volume id/{print $2}')"
if [[ -z "$VOLID" ]]; then
    VOLID="NOVA_OS_${NOVA_VERSION}_${NOVA_ARCH}"
    warn "Could not detect original volume id; using $VOLID (boot may fail)"
fi

xorriso \
    -indev "$ORIGINAL_ISO" \
    -outdev "$OUTPUT_ISO" \
    -volid "$VOLID" \
    -boot_image any replay \
    -map "$ISO_DIR" / \
    -changes_pending yes \
    2>&1 | tee -a /tmp/xorriso-overlay.log

log "✓ ISO created: $OUTPUT_ISO"

# ─── Generate Checksum ────────────────────────────────────────────────────────

log "Generating SHA256 checksum..."
cd "$(dirname "$OUTPUT_ISO")"
sha256sum "$(basename "$OUTPUT_ISO")" > "$(basename "$OUTPUT_ISO").sha256"
cd - >/dev/null

log "✓ Build complete"
