#!/bin/bash
# Runs inside the build container: unpack Debian's kernel source, patch, configure, build .debs.
set -euo pipefail
cd /src
. ./versions.env
W=/work/kernel; mkdir -p "$W" /work/debs
if [ ! -e "$W/linux/.patched" ]; then
  [ ! -e "$W/linux" ] || { echo "$W/linux is incomplete; remove it and rerun" >&2; exit 1; }
  mkdir "$W/linux"
  tar -xf /usr/src/linux-source-6.12.tar.xz -C "$W/linux" --strip-components=1
  for p in kernel/patches/*.patch; do patch -s -d "$W/linux" -p1 --no-backup-if-mismatch < "$p"; done
  touch "$W/linux/.patched"
fi
cd "$W/linux"
export ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf- LC_ALL=C TZ=UTC
export KBUILD_BUILD_USER=pfc200 KBUILD_BUILD_HOST=build KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH=$(date -u -d "${SNAPSHOT_DEBIAN:0:8}" +%s)
export KBUILD_BUILD_TIMESTAMP="@$SOURCE_DATE_EPOCH"
export KCONFIG_NOTIMESTAMP=1
# Other SoC families out of Debian's multi-platform config; keep AM33xx.
sed -E '/^CONFIG_(ARCH|SOC)_[A-Z0-9_]+=y/{/^CONFIG_ARCH_(HAS|WANT|SUPPORTS|USE|HAVE|SELECT|MULTI|OMAP|FORCE|KEEP|MMAP|NR|SPARSEMEM|FLATMEM|DMA|32BIT|STACK|OPTIONAL|MIGHT|SUSPEND|HIBERNATION|BINFMT|CLOCKSOURCE|INLINE|IPC|NEED|PROC)/!{/AM33XX/!s/^(CONFIG_[A-Z0-9_]+)=y/# \1 is not set/}}' \
  /opt/debian-kernel/config > .config
scripts/kconfig/merge_config.sh -m .config /src/kernel/pfc200.config >/dev/null
make -s olddefconfig
# Every line of the fragment must have survived.
fail=0
while read -r l; do case $l in
  "# CONFIG_"*" is not set") s=${l#\# }; s=${s%% *}; ! grep -q "^$s=" .config || { echo "config: $s should be off" >&2; fail=1; };;
  CONFIG_*) grep -qxF "$l" .config || { echo "config: missing $l (have: $(grep -E "^(# )?${l%%=*}[ =]" .config || echo nothing))" >&2; fail=1; };;
esac; done < /src/kernel/pfc200.config
[ $fail = 0 ]
[ "${1:-}" != config ] || exit 0
make -j"$(nproc)" zImage modules ti/omap/am335x-pfc-750_8212.dtb
