#!/bin/bash
# Builds what a GitHub release needs, in out/release: the public image (no login in it), compressed, and install.sh.
# Usage: scripts/release.sh VERSION     for example v1.0. Publishes nothing.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
V=${1:-}; [[ $V =~ ^v[0-9][0-9.]*$ ]] || { sed -n '2,3p' "$0"; exit 2; }
N=pfc200-750-8212-debian13; O=out/release
PFC_GENERIC=1 ./build.sh
PFC_GENERIC=1 test/check-image.sh
bytes=$(stat -c %s $O/$N.img); [ $((bytes % 1048576)) = 0 ]
root=$(sfdisk -d $O/$N.img | sed -n 's/.*img2.*size= *\([0-9]*\).*/\1/p')
# crc32 and 8 MiB of memory: the controller unpacks with busybox
nice xz -T32 -9 --lzma2=dict=8MiB --check=crc32 -kf $O/$N.img
names=$(tar -xOf build/work/rootfs.tar ./etc/passwd ./etc/group | cut -d: -f1 | sort -u | tr '\n' ' ')
sed -e "s/@VERSION@/$V/" -e "s/@SUM@/$(cut -c1-64 $O/$N.img.sha256)/" -e "s/@MIB@/$((bytes / 1048576))/" \
  -e "s/@ROOT_MIB@/$((root / 2048))/" -e "s/@RESERVED@/${names% }/" install/install.sh.in > $O/install.sh
! grep -n '@[A-Z_]*@' $O/install.sh
sh -n $O/install.sh
(cd $O; sha256sum $N.img.xz install.sh > SHA256SUMS); ls -l $O
