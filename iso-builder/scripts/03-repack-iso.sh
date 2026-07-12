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

    local dirs=(config scripts nova-core nova-voice nova-exec nova-screen nova-shell docs Makefile README.md AGENT_SPEC.md)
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

    # Make shell scripts executable
    find "$payload_dir" -type f -name "*.sh" -exec chmod +x {} \; 2>/dev/null || true

    # Update GRUB
    local grub_cfg="$ISO_DIR/boot/grub/grub.cfg"
    [[ -f "$grub_cfg" ]] || fail "GRUB config not found: $grub_cfg"

    local nova_entries='
menuentry "Install NOVA OS (autoinstall)" {
    set gfxpayload=keep
    linux   /casper/vmlinuz quiet autoinstall ds=nocloud;s=/cdrom/nocloud/ ---
    initrd  /casper/initrd
}

menuentry "Install NOVA OS (autoinstall, debug shell)" {
    set gfxpayload=keep
    linux   /casper/vmlinuz quiet autoinstall ds=nocloud;s=/cdrom/nocloud/ debug-initrd ---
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

if [[ "$NOVA_INJECT_AUTOINSTALL" == "1" ]] && ! grep -q 'Install NOVA OS (autoinstall)' "$ISO_DIR/boot/grub/grub.cfg" 2>/dev/null; then
    inject_nova_config
fi

# ─── Rebuild Squashfs ─────────────────────────────────────────────────────────

log "Rebuilding squashfs ($SQUASHFS_IMG) with zstd compression..."
mksquashfs "$SQUASHFS_DIR" "$SQUASHFS_PATH" \
    -comp zstd -Xcompression-level 15 \
    -noappend -wildcards \
    -e "boot/grub" -e "casper"

# Remove the original squashfs backup created by 01-extract-iso.sh so it
# doesn't bloat the final ISO.
ORIG_BACKUP="$ISO_DIR/${SQUASHFS_IMG}.orig"
if [[ -f "$ORIG_BACKUP" ]]; then
    log "Removing original squashfs backup: $ORIG_BACKUP"
    rm -f "$ORIG_BACKUP"
fi

# ─── Regenerate Manifest ──────────────────────────────────────────────────────

log "Regenerating manifest ($SQUASHFS_MANIFEST)..."
if command -v chroot >/dev/null 2>&1 && chroot "$SQUASHFS_DIR" dpkg-query -W --showformat='${Package} ${Version}\n' > "$MANIFEST" 2>/dev/null; then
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
find . -type f -not -path './md5sum.txt' -not -path './boot.catalog' \
    -exec md5sum {} + 2>/dev/null | sed 's| \./| |' > md5sum.txt || true
cd - >/dev/null

# ─── Build ISO ────────────────────────────────────────────────────────────────

log "Building bootable ISO: $OUTPUT_ISO"
mkdir -p "$(dirname "$OUTPUT_ISO")"

VOLID="NOVA OS ${NOVA_VERSION} ${NOVA_ARCH}"

XORRISO_CMD=(
    xorriso -as mkisofs
    -iso-level 3
    -full-iso9660-filenames
    -volid "$VOLID"
    -eltorito-boot "$ELTORITO_IMG"
    -no-emul-boot -boot-load-size 4 -boot-info-table
    --eltorito-catalog "$BOOT_CATALOG"
)

if [[ -n "${EFI_IMG:-}" && -f "$ISO_DIR/$EFI_IMG" ]]; then
    XORRISO_CMD+=(
        -eltorito-alt-boot
        -e "$EFI_IMG"
        -no-emul-boot -isohybrid-gpt-basdat
    )
fi

XORRISO_CMD+=(-output "$OUTPUT_ISO" "$ISO_DIR")

"${XORRISO_CMD[@]}"

log "✓ ISO created: $OUTPUT_ISO"

# ─── Generate Checksum ────────────────────────────────────────────────────────

log "Generating SHA256 checksum..."
cd "$(dirname "$OUTPUT_ISO")"
sha256sum "$(basename "$OUTPUT_ISO")" > "$(basename "$OUTPUT_ISO").sha256"
cd - >/dev/null

log "✓ Build complete"
