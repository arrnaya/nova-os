#!/usr/bin/env bash
# flash-usb.sh — NOVA OS USB Flash Tool (Bash version)
# Safe USB flashing with device validation, progress, and verification.
#
# Usage:
#   sudo ./flash-usb.sh --iso nova-os-installer.iso --device /dev/sdX
#   sudo ./flash-usb.sh --list
#   sudo ./flash-usb.sh --iso nova-os.iso --device /dev/sdX --verify

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
BLOCK_SIZE="4M"
MIN_USB_SIZE_GB=8

# ─── Colors ────────────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${BLUE}[NOVA-USB]${NC} $*"; }
ok()    { echo -e "${GREEN}[NOVA-USB]${NC} $*"; }
warn()  { echo -e "${YELLOW}[NOVA-USB]${NC} $*" >&2; }
error() { echo -e "${RED}[NOVA-USB]${NC} $*" >&2; }

# ─── Usage ─────────────────────────────────────────────────────────────────────

usage() {
    cat << EOF
Usage: sudo $SCRIPT_NAME [OPTIONS]

Required:
  -i, --iso FILE       Path to NOVA OS ISO file
  -d, --device DEV     Target USB block device (e.g. /dev/sdb)

Optional:
  -l, --list           List removable USB devices and exit
  -v, --verify         Verify flash after writing
  -y, --yes            Skip confirmation prompt (DANGEROUS)
  -h, --help           Show this help

Examples:
  sudo $SCRIPT_NAME --iso nova-os-installer.iso --device /dev/sdb
  sudo $SCRIPT_NAME --list
  sudo $SCRIPT_NAME -i nova-os.iso -d /dev/sdc -v
EOF
}

# ─── Device Discovery ──────────────────────────────────────────────────────────

list_devices() {
    info "Scanning for removable USB devices..."
    echo

    local found=0
    while IFS= read -r line; do
        local name size type rm model vendor
        name=$(echo "$line" | jq -r '.name // empty')
        size=$(echo "$line" | jq -r '.size // empty')
        type=$(echo "$line" | jq -r '.type // empty')
        rm=$(echo "$line" | jq -r '.rm // empty')
        model=$(echo "$line" | jq -r '.model // empty')
        vendor=$(echo "$line" | jq -r '.vendor // empty')

        [[ "$type" == "disk" ]] || continue
        [[ "$rm" == "true" || "$rm" == "1" ]] || continue

        # Parse size to GB
        local size_gb=0
        if [[ "$size" =~ ^([0-9.]+)G$ ]]; then
            size_gb="${BASH_REMATCH[1]}"
        elif [[ "$size" =~ ^([0-9.]+)T$ ]]; then
            size_gb=$(echo "${BASH_REMATCH[1]} * 1000" | bc -l)
        elif [[ "$size" =~ ^([0-9.]+)M$ ]]; then
            size_gb=$(echo "${BASH_REMATCH[1]} / 1000" | bc -l)
        fi

        if (( $(echo "$size_gb < $MIN_USB_SIZE_GB" | bc -l) )); then
            continue
        fi

        if [[ $found -eq 0 ]]; then
            echo -e "${CYAN}Available Removable USB Devices:${NC}"
            printf "%-12s %-10s %-40s\n" "Device" "Size" "Model"
            printf "%-70s\n" "----------------------------------------------------------------------"
        fi
        found=1

        local display_model="${vendor} ${model}" 
        display_model="${display_model//  / }"
        display_model="${display_model:0:38}"
        [[ -z "$display_model" ]] && display_model="Unknown"

        printf "%-12s %-10s %-40s\n" "/dev/$name" "$size" "$display_model"
    done < <(lsblk -J -o NAME,SIZE,TYPE,RM,MODEL,VENDOR 2>/dev/null | jq -c '.blockdevices[]' 2>/dev/null)

    if [[ $found -eq 0 ]]; then
        warn "No removable USB devices found. Insert a USB drive and try again."
    else
        printf "%-70s\n" "----------------------------------------------------------------------"
        echo
    fi
}

# ─── Safety Checks ─────────────────────────────────────────────────────────────

check_root() {
    if [[ $EUID -ne 0 ]]; then
        error "This tool must be run as root (sudo)."
        error "Run: sudo $SCRIPT_NAME --iso $ISO --device $DEVICE"
        exit 1
    fi
}

is_system_device() {
    local dev="$1"
    local dev_name
    dev_name=$(basename "$dev")

    # Check if any partition is mounted at /, /boot, /home
    while IFS= read -r mp; do
        case "$mp" in
            /|/boot|/boot/efi|/home)
                return 0
                ;;
        esac
    done < <(findmnt -n -o TARGET -S "$dev" 2>/dev/null || true)

    return 1
}

confirm_device() {
    local device="$1"
    local iso_size="$2"

    if [[ ! -e "$device" ]]; then
        error "Device $device does not exist."
        return 1
    fi

    if is_system_device "$device"; then
        error "REFUSING TO FLASH: $device appears to be a system disk!"
        error "This would destroy your operating system. Aborting."
        return 1
    fi

    # Check device size
    local dev_size_bytes
    dev_size_bytes=$(blockdev --getsize64 "$device" 2>/dev/null || echo 0)
    local dev_size_gb=$((dev_size_bytes / 1024 / 1024 / 1024))
    local iso_size_gb=$((iso_size / 1024 / 1024 / 1024))

    if [[ $dev_size_gb -lt $iso_size_gb ]]; then
        error "USB device (${dev_size_gb} GB) is smaller than ISO (${iso_size_gb} GB)."
        return 1
    fi

    echo
    echo -e "${RED}============================================================${NC}"
    echo -e "${RED}  WARNING: DESTRUCTIVE OPERATION${NC}"
    echo -e "${RED}============================================================${NC}"
    echo "  Target device: $device"
    echo "  ISO size:      ${iso_size_gb} GB"
    echo
    echo -e "  All data on $device will be ${RED}PERMANENTLY ERASED${NC}."
    echo

    read -rp "  Type the device name ($device) to confirm: " response
    if [[ "$response" != "$device" ]]; then
        error "Confirmation failed. Aborting."
        return 1
    fi

    return 0
}

unmount_device() {
    local device="$1"
    info "Unmounting $device partitions..."
    # Unmount all partitions
    for mp in $(lsblk -n -o MOUNTPOINT "$device" 2>/dev/null | grep -v '^$'); do
        umount "$mp" 2>/dev/null || true
    done
}

# ─── Flashing ──────────────────────────────────────────────────────────────────

flash_iso() {
    local iso_path="$1"
    local device="$2"
    local iso_size
    iso_size=$(stat -c%s "$iso_path")
    local iso_size_gb=$((iso_size / 1024 / 1024 / 1024))

    info "Flashing $(basename "$iso_path") (${iso_size_gb} GB) to $device"
    info "This may take 5-30 minutes. Do not interrupt."

    if command -v pv &>/dev/null; then
        info "Using pv for progress display..."
        pv -ptebar "$iso_path" | dd of="$device" bs="$BLOCK_SIZE" status=none
    else
        dd if="$iso_path" of="$device" bs="$BLOCK_SIZE" status=progress
    fi

    sync
    ok "Flash complete: $device"
}

verify_flash() {
    local iso_path="$1"
    local device="$2"
    info "Verifying flash integrity..."

    local iso_hash dev_hash
    iso_hash=$(sha256sum "$iso_path" | awk '{print $1}')
    local iso_size
    iso_size=$(stat -c%s "$iso_path")

    dev_hash=$(head -c "$iso_size" "$device" | sha256sum | awk '{print $1}')

    if [[ "$iso_hash" == "$dev_hash" ]]; then
        ok "Verification passed — USB flash is bit-perfect."
        return 0
    else
        error "Verification FAILED — USB flash is corrupted!"
        error "  ISO digest:  $iso_hash"
        error "  USB digest:  $dev_hash"
        return 1
    fi
}

# ─── Argument Parsing ──────────────────────────────────────────────────────────

ISO=""
DEVICE=""
LIST_MODE=false
VERIFY=false
YES=false

while [[ $# -gt 0 ]]; do
    case $1 in
        -i|--iso)
            ISO="$2"
            shift 2
            ;;
        -d|--device)
            DEVICE="$2"
            shift 2
            ;;
        -l|--list)
            LIST_MODE=true
            shift
            ;;
        -v|--verify)
            VERIFY=true
            shift
            ;;
        -y|--yes)
            YES=true
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            error "Unknown option: $1"
            usage
            exit 1
            ;;
    esac
done

# ─── Main ──────────────────────────────────────────────────────────────────────

if $LIST_MODE; then
    list_devices
    exit 0
fi

if [[ -z "$ISO" || -z "$DEVICE" ]]; then
    error "--iso and --device are required (or use --list)"
    usage
    exit 1
fi

if [[ ! -f "$ISO" ]]; then
    error "ISO file not found: $ISO"
    exit 1
fi

check_root
unmount_device "$DEVICE"

if ! $YES; then
    local iso_size
    iso_size=$(stat -c%s "$ISO")
    if ! confirm_device "$DEVICE" "$iso_size"; then
        exit 1
    fi
fi

flash_iso "$ISO" "$DEVICE"

if $VERIFY; then
    if ! verify_flash "$ISO" "$DEVICE"; then
        exit 1
    fi
fi

echo
ok "============================================================"
ok "  NOVA OS USB drive ready!"
ok "============================================================"
echo
info "Next steps:"
info "  1. Eject the USB drive:  sudo eject $DEVICE"
info "  2. Insert it into your target machine"
info "  3. Boot from USB (usually F12, F2, or Del during startup)"
info "  4. Select 'Install NOVA OS (autoinstall)' from GRUB"
echo
