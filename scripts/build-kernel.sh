#!/bin/bash
# Runs inside the build container: unpack Debian's kernel source, patch, configure, build .debs.
set -euo pipefail
cd /src
. ./versions.env
K=$(cat kernel/patches/*.patch versions.env | sha256sum | cut -c1-12)
W=/work/kernel/$K; mkdir -p /work/kernel
# A changed patch series gets a fresh tree.
if [ ! -e "$W/.patched" ]; then
  [ ! -e "$W" ] || { echo "$W is incomplete; remove it and rerun" >&2; exit 1; }
  mkdir "$W"
  tar -xf /usr/src/linux-source-6.12.tar.xz -C "$W" --strip-components=1
  for p in kernel/patches/*.patch; do patch -s -d "$W" -p1 --no-backup-if-mismatch < "$p"; done
  touch "$W/.patched"
fi
cd "$W"
export ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf- LC_ALL=C TZ=UTC
export KBUILD_BUILD_USER=pfc200 KBUILD_BUILD_HOST=build KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH=$(date -u -d "${SNAPSHOT_DEBIAN:0:8}" +%s)
export KBUILD_BUILD_TIMESTAMP="@$SOURCE_DATE_EPOCH"
export KCONFIG_NOTIMESTAMP=1
export LOCALVERSION=-$PFC_KERNEL_REVISION-pfc200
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
make -s -j"$(nproc)" zImage modules ti/omap/am335x-pfc-750_8212.dtb

REL=$(cat include/config/kernel.release)
VER=${KERNEL_DEB_VERSION%-*}-$PFC_KERNEL_REVISION
[ "$REL" = "$VER-pfc200" ] || { echo "unexpected kernel release $REL" >&2; exit 1; }
D=$(mktemp -d /tmp/kdeb.XXXXXX); chmod 755 "$D"
make -s -j"$(nproc)" INSTALL_MOD_PATH="$D/usr" INSTALL_MOD_STRIP=1 DEPMOD=true modules_install
find "$D/usr/lib/modules/$REL" -maxdepth 1 -type l -delete
mkdir -p "$D/boot" "$D/DEBIAN" "$D/usr/lib/linux-image-$REL" "$D/usr/share/doc/linux-image-$REL"
cp arch/arm/boot/zImage "$D/boot/vmlinuz-$REL"
cp .config "$D/boot/config-$REL"; cp System.map "$D/boot/System.map-$REL"
cp arch/arm/boot/dts/ti/omap/am335x-pfc-750_8212.dtb "$D/usr/lib/linux-image-$REL/"
printf 'Linux %s: GPL-2.0, see /usr/share/common-licenses/GPL-2\nSource: Debian linux-source-6.12 %s plus the patches in kernel/patches.\n' "$REL" "$KERNEL_DEB_VERSION" > "$D/usr/share/doc/linux-image-$REL/copyright"
cat > "$D/DEBIAN/control" <<E
Package: linux-image-$REL
Version: $VER
Architecture: armhf
Maintainer: PFC200 Jailbreak <root@localhost>
Section: kernel
Priority: optional
Depends: kmod
Provides: linux-image
Description: Linux $REL for the WAGO PFC200 G2 (750-8212)
E
printf '#!/bin/sh\nset -e\ndepmod %s\n[ ! -d /etc/kernel/postinst.d ] || run-parts --arg=%s --arg=/boot/vmlinuz-%s /etc/kernel/postinst.d\n' "$REL" "$REL" "$REL" > "$D/DEBIAN/postinst"
printf '#!/bin/sh\nset -e\n[ "$1" != purge ] && [ "$1" != remove ] && exit 0\n[ ! -d /etc/kernel/postrm.d ] || run-parts --arg=%s --arg=/boot/vmlinuz-%s /etc/kernel/postrm.d\n' "$REL" "$REL" > "$D/DEBIAN/postrm"
chmod 755 "$D/DEBIAN/postinst" "$D/DEBIAN/postrm" "$D/boot/vmlinuz-$REL"
mkdir -p /work/debs
dpkg-deb --root-owner-group -Zxz -b "$D" /work/debs/ 
M=$(mktemp -d /tmp/kmeta.XXXXXX); chmod 755 "$M"; mkdir "$M/DEBIAN"
cat > "$M/DEBIAN/control" <<E
Package: linux-image-pfc200
Version: $VER
Architecture: armhf
Maintainer: PFC200 Jailbreak <root@localhost>
Section: kernel
Priority: optional
Depends: linux-image-$REL (= $VER)
Description: current Linux kernel for the WAGO PFC200 G2 (750-8212)
E
dpkg-deb --root-owner-group -b "$M" /work/debs/
