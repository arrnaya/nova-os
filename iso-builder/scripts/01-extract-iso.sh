#!/usr/bin/env bash
# 01-extract-iso.sh — Extract Ubuntu base ISO for remastering
# Usage: ./01-extract-iso.sh <base-iso> <extract-dir>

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

log "Extracted to: $EXTRACT_DIR"

# ─── Extract Squashfs ─────────────────────────────────────────────────────────

SQUASHFS_IMG="$EXTRACT_DIR/casper/filesystem.squashfs"
SQUASHFS_DIR="${EXTRACT_DIR%/*}/squashfs"

[[ -f "$SQUASHFS_IMG" ]] || fail "Squashfs image not found: $SQUASHFS_IMG"

log "Unsquashing filesystem to: $SQUASHFS_DIR"
mkdir -p "$SQUASHFS_DIR"
unsquashfs -f -d "$SQUASHFS_DIR" "$SQUASHFS_IMG"

# Backup original squashfs
mv "$SQUASHFS_IMG" "$SQUASHFS_IMG.orig"

log "✓ ISO and squashfs extracted successfully"
log "  ISO root:    $EXTRACT_DIR"
log "  Squashfs:    $SQUASHFS_DIR"
