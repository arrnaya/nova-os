#!/usr/bin/env bash
# 03-repack-iso.sh — Repack squashfs and build bootable ISO
# Usage: ./03-repack-iso.sh <iso-extract-dir> <squashfs-dir> <output-iso>

set -euo pipefail

ISO_DIR="${1:-}"
SQUASHFS_DIR="${2:-}"
OUTPUT_ISO="${3:-}"
NOVA_VERSION="${NOVA_VERSION:-1.0.0}"
NOVA_ARCH="${NOVA_ARCH:-amd64}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
fail() { echo "[ERROR] $*" >&2; exit 1; }

[[ -n "$ISO_DIR" && -n "$SQUASHFS_DIR" && -n "$OUTPUT_ISO" ]] || \
    fail "Usage: $0 <iso-dir> <squashfs-dir> <output-iso>"

[[ -d "$ISO_DIR" ]] || fail "ISO directory not found: $ISO_DIR"
[[ -d "$SQUASHFS_DIR" ]] || fail "Squashfs directory not found: $SQUASHFS_DIR"

command -v mksquashfs >/dev/null 2>&1 || fail "mksquashfs not installed"
command -v xorriso >/dev/null 2>&1 || fail "xorriso not installed"

# ─── Rebuild Squashfs ─────────────────────────────────────────────────────────

log "Rebuilding squashfs with zstd compression..."

SQUASHFS_IMG="$ISO_DIR/casper/filesystem.squashfs"
mksquashfs "$SQUASHFS_DIR" "$SQUASHFS_IMG" \
    -comp zstd -Xcompression-level 15 \
    -noappend -wildcards \
    -e "boot/grub" -e "casper"

# ─── Regenerate Manifest ──────────────────────────────────────────────────────

MANIFEST="$ISO_DIR/casper/filesystem.manifest"
log "Regenerating manifest..."
chroot "$SQUASHFS_DIR" dpkg-query -W --showformat='${Package} ${Version}\n' > "$MANIFEST"

# ─── Update MD5 Sums ──────────────────────────────────────────────────────────

log "Updating md5sum.txt..."
cd "$ISO_DIR"
find . -type f -not -path './md5sum.txt' -not -path './boot.catalog' \
    -exec md5sum {} + | sed 's| \./| |' > md5sum.txt
cd - >/dev/null

# ─── Build ISO ────────────────────────────────────────────────────────────────

log "Building bootable ISO: $OUTPUT_ISO"
mkdir -p "$(dirname "$OUTPUT_ISO")"

VOLID="NOVA OS ${NOVA_VERSION} ${NOVA_ARCH}"

# Check for EFI image
EFI_IMG="$ISO_DIR/EFI/boot/bootx64.efi"

if [[ -f "$EFI_IMG" ]]; then
    xorriso -as mkisofs \
        -iso-level 3 \
        -full-iso9660-filenames \
        -volid "$VOLID" \
        -eltorito-boot boot/grub/eltorito.img \
        -no-emul-boot -boot-load-size 4 -boot-info-table \
        --eltorito-catalog boot/grub/boot.cat \
        -eltorito-alt-boot \
        -e EFI/boot/bootx64.efi \
        -no-emul-boot -isohybrid-gpt-basdat \
        -output "$OUTPUT_ISO" \
        "$ISO_DIR"
else
    xorriso -as mkisofs \
        -iso-level 3 \
        -full-iso9660-filenames \
        -volid "$VOLID" \
        -eltorito-boot boot/grub/eltorito.img \
        -no-emul-boot -boot-load-size 4 -boot-info-table \
        --eltorito-catalog boot/grub/boot.cat \
        -output "$OUTPUT_ISO" \
        "$ISO_DIR"
fi

log "✓ ISO created: $OUTPUT_ISO"

# ─── Generate Checksum ────────────────────────────────────────────────────────

log "Generating SHA256 checksum..."
cd "$(dirname "$OUTPUT_ISO")"
sha256sum "$(basename "$OUTPUT_ISO")" > "$(basename "$OUTPUT_ISO").sha256"
cd - >/dev/null

log "✓ Build complete"
