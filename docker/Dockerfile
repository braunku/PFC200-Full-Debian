ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG SNAPSHOT_DEBIAN
ARG SNAPSHOT_SECURITY
ARG KERNEL_DEB_VERSION
ARG KERNEL_ABI
# Build tools and kernel source come from dated Debian snapshots, so rebuilds match.
RUN rm -f /etc/apt/sources.list.d/*; \
 printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s trixie main\ndeb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s trixie-updates main\ndeb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/%s trixie-security main\n' \
   "$SNAPSHOT_DEBIAN" "$SNAPSHOT_DEBIAN" "$SNAPSHOT_SECURITY" > /etc/apt/sources.list; \
 printf 'Acquire::Retries "5";\n' > /etc/apt/apt.conf.d/80retries; \
 dpkg --add-architecture armhf && apt-get update && \
 apt-get install -y --no-install-recommends \
   crossbuild-essential-armhf bc bison flex kmod cpio rsync python3 xz-utils zstd \
   libssl-dev libelf-dev debhelper device-tree-compiler patch git ca-certificates \
   mmdebstrap qemu-user arch-test libarchive13t64 e2fsprogs dosfstools mtools fdisk util-linux uidmap \
   apt-utils gnupg gpgv file fakeroot libopen62541-1.4-dev:armhf \
   "linux-source-6.12=${KERNEL_DEB_VERSION}" && \
 mkdir -p /opt/debian-kernel && cd /opt/debian-kernel && \
 apt-get download "linux-image-${KERNEL_ABI}:armhf" && dpkg-deb -x linux-image-*.deb x && \
 cp "x/boot/config-${KERNEL_ABI}" config && rm -rf x linux-image-*.deb && \
 rm -rf /var/lib/apt/lists/*
