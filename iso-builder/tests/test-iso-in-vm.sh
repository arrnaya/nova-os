#!/usr/bin/env bash
# test-iso-in-vm.sh — End-to-end ISO test with QEMU/KVM
# Usage: ./test-iso-in-vm.sh <path-to-iso>
#
# Boots the ISO once (-boot once=d), lets Subiquity install to disk, then
# continues booting from disk for first-boot setup and health checks.

set -euo pipefail

ISO="${1:-}"
[[ -n "$ISO" ]] || { echo "Usage: $0 <path-to-iso>" >&2; exit 1; }
[[ -f "$ISO" ]] || { echo "ISO not found: $ISO" >&2; exit 1; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_DIR="${SCRIPT_DIR}/../work/vm-test"
DISK="$TEST_DIR/nova-test-disk.qcow2"
LOG="$TEST_DIR/vm-serial.log"
MONITOR_SOCK="$TEST_DIR/qemu-monitor.sock"
SSH_KEY="$TEST_DIR/nova-test-key"
VM_NAME="nova-test"

mkdir -p "$TEST_DIR"

# Create a 120 GB sparse disk for the test install
if [[ ! -f "$DISK" ]]; then
    echo "Creating test disk: $DISK"
    qemu-img create -f qcow2 "$DISK" 120G
fi

# Ensure a valid SSH key exists for the nova user
if [[ ! -f "$SSH_KEY" ]]; then
    echo "Generating SSH test key: $SSH_KEY"
    ssh-keygen -t ed25519 -C "nova-test@nova-os" -f "$SSH_KEY" -N ""
fi

echo "Starting VM with ISO for autoinstall test..."
echo "  ISO:     $ISO"
echo "  Disk:    $DISK"
echo "  Log:     $LOG"
echo "  SSH key: $SSH_KEY"

# Remove stale monitor socket
rm -f "$MONITOR_SOCK"

# Run QEMU headless with serial console redirected to log.
# -boot once=d boots from CD once, then continues from disk after the
# installer reboots.  This avoids an install-loop and lets first-boot run
# in the same VM session.
qemu-system-x86_64 \
    -name "$VM_NAME" \
    -enable-kvm \
    -m 16384 \
    -smp 4 \
    -cpu host \
    -drive "file=$DISK,format=qcow2,if=virtio" \
    -cdrom "$ISO" \
    -boot once=d \
    -netdev user,id=net0,hostfwd=tcp::2222-:22 \
    -device virtio-net-pci,netdev=net0 \
    -nographic \
    -serial file:"$LOG" \
    -monitor unix:"$MONITOR_SOCK",server,nowait \
    &

QEMU_PID=$!
echo "QEMU PID: $QEMU_PID"

cleanup_qemu() {
    if [[ -S "$MONITOR_SOCK" ]]; then
        echo "Sending shutdown via QEMU monitor..."
        printf 'system_powerdown\n' | nc -U "$MONITOR_SOCK" 2>/dev/null || true
        sleep 5
    fi
    if kill -0 "$QEMU_PID" 2>/dev/null; then
        echo "Killing QEMU..."
        kill "$QEMU_PID" 2>/dev/null || true
        wait "$QEMU_PID" 2>/dev/null || true
    fi
}

# Wait for SSH to come up. Subiquity creates the nova user during autoinstall
# and openssh-server is installed, so SSH should be available once the target
# system reboots.
echo "Waiting for SSH to become available (timeout: 90 min)..."

TIMEOUT=5400  # 90 minutes
ELAPSED=0
SSH_UP=false

ssh_cmd() {
    ssh -o StrictHostKeyChecking=no -o ConnectTimeout=5 -o IdentityFile="$SSH_KEY" -p 2222 nova@localhost "$@" 2>/dev/null
}

while [[ $ELAPSED -lt $TIMEOUT ]]; do
    sleep 30
    ELAPSED=$((ELAPSED + 30))

    if ssh_cmd "echo ssh-ready" | grep -q ssh-ready; then
        SSH_UP=true
        echo "SSH available after ${ELAPSED}s"
        break
    fi

    # Check for autoinstall failure dump on the serial console
    if [[ -f "$LOG" ]] && grep -q "=== NOVA OS install failed" "$LOG" 2>/dev/null; then
        echo "Autoinstall failure detected after ${ELAPSED}s"
        break
    fi

    # If the VM died early, stop waiting
    if ! kill -0 "$QEMU_PID" 2>/dev/null; then
        echo "QEMU process exited after ${ELAPSED}s"
        break
    fi
done

if [[ "$SSH_UP" != true ]]; then
    echo "ERROR: SSH did not become available within timeout or autoinstall failed."
    echo "Last 100 lines of serial log:"
    tail -n 100 "$LOG" 2>/dev/null || true
    cleanup_qemu
    exit 1
fi

# Wait for the first-boot installer to finish.
echo ""
echo "SSH is up. Waiting for NOVA first-boot installer to complete..."

ELAPSED=0
INSTALL_DONE=false
while [[ $ELAPSED -lt 1800 ]]; do
    sleep 30
    ELAPSED=$((ELAPSED + 30))

    # The wrapper creates this flag on success.
    if ssh_cmd "test -f /opt/nova/.first-boot-done && echo done" | grep -q done; then
        INSTALL_DONE=true
        echo "First-boot installation completed after ${ELAPSED}s"
        break
    fi

    # Also detect the success message written to the serial console.
    if [[ -f "$LOG" ]] && grep -q "NOVA OS first-boot installation completed successfully" "$LOG" 2>/dev/null; then
        INSTALL_DONE=true
        echo "First-boot completion detected on serial console after ${ELAPSED}s"
        break
    fi

    # Detect explicit failure from the wrapper
    if [[ -f "$LOG" ]] && grep -q "ERROR: NOVA OS first-boot installation failed" "$LOG" 2>/dev/null; then
        echo "First-boot failure detected after ${ELAPSED}s"
        break
    fi

    if ! kill -0 "$QEMU_PID" 2>/dev/null; then
        echo "QEMU process exited after ${ELAPSED}s"
        break
    fi
done

if [[ "$INSTALL_DONE" != true ]]; then
    echo "ERROR: First-boot installation did not complete within timeout or failed."
    echo "Last 100 lines of serial log:"
    tail -n 100 "$LOG" 2>/dev/null || true
    echo ""
    echo "First-boot log tail:"
    ssh_cmd "sudo tail -n 50 /var/log/nova-firstboot.log" 2>/dev/null || true
    cleanup_qemu
    exit 1
fi

echo ""
echo "Running health checks..."
ssh -o StrictHostKeyChecking=no -o IdentityFile="$SSH_KEY" -p 2222 nova@localhost <<'SSHEOF'
echo "=== System info ==="
uname -a
echo ""
echo "=== Starting NOVA services for health check ==="
sudo systemctl start nova-core nova-voice nova-screen nova-exec nova-performance nova-utility 2>&1 || true
sleep 5
echo ""
echo "=== Service status ==="
systemctl --no-pager --user status nova-core nova-voice nova-screen nova-exec nova-performance nova-utility 2>&1 || true
echo ""
echo "=== System service status ==="
sudo systemctl --no-pager status nova-core nova-voice nova-screen nova-exec nova-performance nova-utility 2>&1 || true
echo ""
echo "=== Core health ==="
curl -s http://localhost:8765/health 2>&1 || true
echo ""
echo "=== Voice health ==="
curl -s http://localhost:8766/health 2>&1 || true
echo ""
echo "=== Screen health ==="
curl -s http://localhost:8767/health 2>&1 || true
echo ""
echo "=== Exec health ==="
curl -s http://localhost:8768/health 2>&1 || true
echo ""
echo "=== Performance health ==="
curl -s http://localhost:8769/health 2>&1 || true
echo ""
echo "=== Utility health ==="
curl -s http://localhost:8770/health 2>&1 || true
echo ""
echo "=== NOVA home ==="
ls -la /opt/nova
echo ""
echo "=== Installed NOVA packages ==="
/opt/nova/venv/bin/pip list 2>/dev/null | grep -i nova || true
echo ""
echo "=== Nova status ==="
/opt/nova/bin/nova-status 2>&1 || true
SSHEOF

cleanup_qemu

echo ""
echo "Test complete. Logs: $TEST_DIR"
