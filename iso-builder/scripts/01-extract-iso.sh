#!/usr/bin/env bash
# 01-extract-iso.sh — Extract Ubuntu base ISO for remastering
# Usage: ./01-extract-iso.sh <base-iso> [extract-dir]
#
# Supports both legacy desktop ISOs (casper/filesystem.squashfs) and
# Ubuntu 26.04 Server ISOs with layered squashfs images.

set -euo pipefail

BASE_ISO="${1:-}"
EXTRACT_DIR="${2:-/tmp/nova-iso-build/iso}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
fail() { echo "[ERROR] $*" >&2; exit 1; }

# ─── Validation ───────────────────────────────────────────────────────────────

[[ -n "$BASE_ISO" ]] || fail "Usage: $0 <base-iso> [extract-dir]"
[[ -f "$BASE_ISO" ]] || fail "Base ISO not found: $BASE_ISO"

command -v xorriso >/dev/null 2>&1 || fail "xorriso not installed"
command -v unsquashfs >/dev/null 2>&1 || fail "squashfs-tools not installed"

# ─── Extract ISO ──────────────────────────────────────────────────────────────

mkdir -p "$EXTRACT_DIR"
EXTRACT_DIR="$(cd "$EXTRACT_DIR" && pwd)"

log "Extracting ISO contents with xorriso..."
xorriso -osirrox on -indev "$BASE_ISO" -extract / "$EXTRACT_DIR"

# xorriso preserves ISO permissions, including read-only directories.
# Make the extraction writable so subsequent steps can replace files.
chmod -R u+w "$EXTRACT_DIR"

log "Extracted to: $EXTRACT_DIR"

# ─── Detect Squashfs Layout ───────────────────────────────────────────────────

SQUASHFS_IMG=""
SQUASHFS_MANIFEST=""

if [[ -f "$EXTRACT_DIR/casper/filesystem.squashfs" ]]; then
    # Legacy / desktop ISO layout
    SQUASHFS_IMG="$EXTRACT_DIR/casper/filesystem.squashfs"
    SQUASHFS_MANIFEST="casper/filesystem.manifest"
elif [[ -f "$EXTRACT_DIR/casper/minimal.squashfs" ]]; then
    # Ubuntu 26.04 Desktop ISO layout (base layer)
    SQUASHFS_IMG="$EXTRACT_DIR/casper/minimal.squashfs"
    SQUASHFS_MANIFEST="casper/minimal.manifest"
elif [[ -f "$EXTRACT_DIR/casper/ubuntu-server-minimal.squashfs" ]]; then
    # Ubuntu 26.04 Server ISO layout (base layer)
    SQUASHFS_IMG="$EXTRACT_DIR/casper/ubuntu-server-minimal.squashfs"
    SQUASHFS_MANIFEST="casper/ubuntu-server-minimal.manifest"
else
    fail "No supported squashfs image found in $EXTRACT_DIR/casper/"
fi

SQUASHFS_DIR="${EXTRACT_DIR%/*}/squashfs"
[[ -f "$SQUASHFS_IMG" ]] || fail "Squashfs image not found: $SQUASHFS_IMG"

log "Unsquashing filesystem to: $SQUASHFS_DIR"
mkdir -p "$SQUASHFS_DIR"

# Extract as root so character/block device nodes, xattrs and capabilities
# (all required by the live installer, especially snap-confine) are preserved.
# The tree is intentionally left root-owned: chowning it to the build user
# strips security.capability xattrs and breaks snaps/AppArmor in the live
# environment. Edit files in this directory with sudo, or run the chroot
# customization step (02-chroot-install.sh) which already requires root.
if [[ "$EUID" -ne 0 ]]; then
    sudo unsquashfs -f -d "$SQUASHFS_DIR" "$SQUASHFS_IMG"
else
    unsquashfs -f -d "$SQUASHFS_DIR" "$SQUASHFS_IMG"
fi

# Backup original squashfs
mv "$SQUASHFS_IMG" "$SQUASHFS_IMG.orig"

# ─── Detect Boot Files ────────────────────────────────────────────────────────

ELTORITO_IMG="boot/grub/eltorito.img"
BOOT_CATALOG="boot/grub/boot.cat"
EFI_IMG="EFI/boot/bootx64.efi"

if [[ -f "$EXTRACT_DIR/boot/grub/i386-pc/eltorito.img" ]]; then
    ELTORITO_IMG="boot/grub/i386-pc/eltorito.img"
fi

if [[ -f "$EXTRACT_DIR/boot.catalog" ]]; then
    BOOT_CATALOG="boot.catalog"
elif [[ -f "$EXTRACT_DIR/boot/grub/boot.cat" ]]; then
    BOOT_CATALOG="boot/grub/boot.cat"
fi

[[ -f "$EXTRACT_DIR/$EFI_IMG" ]] || EFI_IMG=""

# ─── Persist Metadata for Repack ──────────────────────────────────────────────

META_FILE="$EXTRACT_DIR/.nova-iso-meta"
cat > "$META_FILE" <<EOF
SQUASHFS_IMG=${SQUASHFS_IMG#$EXTRACT_DIR/}
SQUASHFS_MANIFEST=$SQUASHFS_MANIFEST
ELTORITO_IMG=$ELTORITO_IMG
BOOT_CATALOG=$BOOT_CATALOG
EFI_IMG=$EFI_IMG
BASE_ISO_NAME=$(basename "$BASE_ISO")
EOF

log "✓ ISO and squashfs extracted successfully"
log "  ISO root:     $EXTRACT_DIR"
log "  Squashfs:     $SQUASHFS_DIR"
log "  Manifest:     $SQUASHFS_MANIFEST"
log "  Boot image:   $ELTORITO_IMG"
log "  Boot catalog: $BOOT_CATALOG"
[[ -n "$EFI_IMG" ]] && log "  EFI image:    $EFI_IMG"
