#!/bin/bash
# Runs as root in a privileged build container. Registers qemu-arm in a private
# binfmt_misc instance (own user namespace), so the host's settings are not touched.
set -euo pipefail
if [ "${1:-}" != inner ]; then
  echo root:100000:65536 > /etc/subuid; echo root:100000:65536 > /etc/subgid
  # the isolated root cannot write to /work, so the archive goes through stdout
  unshare --user --map-root-user --map-auto --mount --pid --fork --mount-proc "$0" inner > /work/rootfs.tar
  exit
fi
cd /src; . ./versions.env
mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
printf '%s' ':qemu-arm:M::\x7fELF\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x28\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/usr/bin/qemu-arm:F' > /proc/sys/fs/binfmt_misc/register
export SOURCE_DATE_EPOCH=$(date -u -d "${SNAPSHOT_DEBIAN:0:8}" +%s)
S=http://snapshot.debian.org/archive
mmdebstrap --mode=root --format=tar --architectures=armhf --variant=important --components=main \
  --aptopt='Acquire::Check-Valid-Until "false"' --aptopt='Acquire::Retries "5"' --aptopt='APT::Install-Recommends "false"' \
  --include=systemd-sysv,systemd-resolved,systemd-timesyncd,dbus,udev,openssh-server,sudo,python3,python3-pip,python3-venv,gcc,g++,make,git,gdb,ca-certificates,iproute2,iputils-ping,locales,kmod,fdisk,dosfstools,e2fsprogs,util-linux-extra,i2c-tools,ethtool,curl,less,nano,pfc200-base,pfc200-kbus,pfc200-web,pfc200-opcua \
  --customize-hook='/src/rootfs/customize.sh "$1"' \
  trixie - \
  "deb $S/debian/$SNAPSHOT_DEBIAN trixie main" \
  "deb $S/debian/$SNAPSHOT_DEBIAN trixie-updates main" \
  "deb $S/debian-security/$SNAPSHOT_SECURITY trixie-security main" \
  "deb [signed-by=/work/repo/pfc200.gpg] copy:/work/repo trixie main"
