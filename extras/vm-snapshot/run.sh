#!/bin/bash
# Linux VM snapshot and restore test on Apple Silicon with Lima (free, open source).
# Creates and deletes only two VMs of its own: splitrestore-vm and splitrestore-vm-snap.
set -euo pipefail
VM=splitrestore-vm; SNAP=splitrestore-vm-snap
OUT="$(cd "$(dirname "$0")/../.." && pwd)/results/extras/vm_snapshot.txt"
command -v limactl >/dev/null || { echo "NOT RUN: Lima is not installed (brew install lima)"; exit 2; }
exec > >(tee "$OUT") 2>&1

now() { python3 -c 'import time; print(time.time())'; }
took() { python3 -c "print(f'{$(now) - $1:.1f} s')"; }
inside() { limactl shell --workdir / "$1" sudo sh -c "$2"; }
drop() { for v in "$VM" "$SNAP"; do limactl delete -f "$v" >/dev/null 2>&1 || true; done; }
trap drop EXIT
drop

echo "Machine: $(uname -m), $(limactl --version)"
t=$(now); limactl start --tty=false --name="$VM" --vm-type=vz --cpus=1 --memory=1 --disk=5 --mount-none --containerd=none template:debian-12 >/dev/null 2>&1
echo "1. Linux VM created and started in $(took "$t"): $(inside $VM 'uname -sm')"

inside $VM 'mkdir -p /srv/orders /srv/files; for i in $(seq 1 200); do echo "order $i amount $((i*50))" > /srv/orders/$i; echo "prescription $i" > /srv/files/$i; done; sync'
BEFORE=$(inside $VM 'cat /srv/orders/* /srv/files/* | sha256sum')
echo "2. 200 orders and 200 files written: ${BEFORE%% *}"

t=$(now); limactl stop "$VM" >/dev/null 2>&1; limactl clone --tty=false "$VM" "$SNAP" >/dev/null 2>&1
echo "3. Snapshot (stop, then copy-on-write clone of the disk) in $(took "$t")"

limactl start --tty=false "$VM" >/dev/null 2>&1
inside $VM 'echo "order 201" > /srv/orders/201; sync; rm -rf /srv/orders /srv/files'
echo "4. One more order written, then the data was destroyed: $(inside $VM 'ls /srv | wc -l') folders left"

t=$(now); limactl delete -f "$VM" >/dev/null 2>&1; limactl start --tty=false "$SNAP" >/dev/null 2>&1
AFTER=$(inside $SNAP 'cat /srv/orders/* /srv/files/* | sha256sum')
echo "5. Restored from the snapshot in $(took "$t"): ${AFTER%% *}"
[ "$BEFORE" = "$AFTER" ] || { echo "RESULT: FAIL, the data differs"; exit 1; }
echo "6. Order 201 after the restore: $(inside $SNAP 'test -e /srv/orders/201 && echo present || echo missing, it was written after the snapshot')"
O=$(inside $SNAP 'ls /srv/orders | wc -l'); F=$(inside $SNAP 'ls /srv/files | wc -l')
echo "7. Orders: $O, files: $F. Both stores come back at the same instant, so there is no TORN damage. The late order is LOST."
echo "RESULT: PASS"
