#!/bin/bash
# Runs unprivileged in the build container: rootfs.tar -> SD card image.
set -euo pipefail
cd /src; . ./versions.env
export SOURCE_DATE_EPOCH=$(date -u -d "${SNAPSHOT_DEBIAN:0:8}" +%s) MTOOLS_SKIP_CHECK=1 LC_ALL=C.UTF-8
N=pfc200-750-8212-debian13; I=/work/$N.img
U=$(printf '%s' "$N-$SNAPSHOT_DEBIAN-$PFC_KERNEL_REVISION" | sha256sum | sed -E 's/^(.{8})(.{4}).(.{3}).(.{3})(.{12}).*/\1-\2-4\3-8\4-\5/')
used=$(tar -tvf /work/rootfs.tar | awk '{s+=$3; n++} END {print int((s + n*4096)/1048576)}')
root=$(( (used * 115 / 100 + 200) / 4 * 4 ))      # MiB
truncate -s 0 "$I"; truncate -s $((4 + 16 + root + 1))M "$I"
sfdisk -q "$I" <<E
label: dos
label-id: 0x${U:0:8}
start=4MiB, size=16MiB, type=c, bootable
start=20MiB, size=${root}MiB, type=83
E
truncate -s 0 /work/p1.img; truncate -s 16M /work/p1.img
mkfs.vfat -F 16 -n PFC200 -i "${U:0:8}" --invariant /work/p1.img >/dev/null
mcopy -m -i /work/p1.img image/README.txt image/pfc200.conf ::/
truncate -s 0 /work/p2.img; truncate -s ${root}M /work/p2.img
# conservative features: the factory barebox (2021.10) has to read this filesystem
mke2fs -q -t ext4 -O ^metadata_csum_seed,^orphan_file,^64bit -L pfc200-root -U "$U" -E hash_seed="$U",lazy_itable_init=0 -d /work/rootfs.tar /work/p2.img
e2fsck -fn /work/p2.img >/dev/null
dd if=/work/p1.img of="$I" bs=1M seek=4 conv=notrunc status=none
dd if=/work/p2.img of="$I" bs=1M seek=20 conv=notrunc,sparse status=none
cp --sparse=always "$I" /out/; cd /out; sha256sum "$N.img" > "$N.img.sha256"; cat "$N.img.sha256"; ls -ls "$N.img"
