# Linux VM snapshot and restore on Apple Silicon

**What it shows.** A snapshot of a whole virtual machine saves every store inside it at the same instant. It therefore
behaves like SplitRestore's aligned plan: no TORN damage, but data written after the snapshot is LOST. MedRoute cannot
use this method for all its data, because managed services and the payment company do not live in one VM.

**Tool.** [Lima](https://lima-vm.io) with Apple's Virtualization framework (`vz`). It is free, needs no account and runs ARM64 Linux
at native speed. `limactl snapshot` is not available for `vz` VMs, so the script stops the VM and makes a
copy-on-write clone of its disk.

## Run

```bash
make vm-snapshot
```

The first run downloads a Debian 12 cloud image. The script creates two VMs, `splitrestore-vm` and
`splitrestore-vm-snap`, and deletes both at the end. It never touches other VMs. The result is written to
[results/extras/vm_snapshot.txt](../../results/extras/vm_snapshot.txt). If Lima is missing, the script prints NOT RUN.

## The same test by hand

1. `limactl start --name=splitrestore-vm --vm-type=vz template:debian-12`
2. Write test data inside the VM and note its checksum.
3. `limactl stop splitrestore-vm`, then `limactl clone splitrestore-vm splitrestore-vm-snap`
4. Start the VM again and delete the data.
5. Delete the damaged VM, start the clone and compare the checksum.

UTM or QEMU can be used in the same way. With QEMU's `qcow2` disks, `qemu-img snapshot` replaces the clone.
