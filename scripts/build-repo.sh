#!/bin/bash
# Runs inside the build container: board packages plus the signed apt repository in /work/repo.
set -euo pipefail
cd /src; . ./versions.env
export SOURCE_DATE_EPOCH=$(date -u -d "${SNAPSHOT_DEBIAN:0:8}" +%s) GNUPGHOME=/keys
for p in pfc200-boot pfc200-base pfc200-kbus pfc200-web; do dpkg-deb --root-owner-group -b packages/$p /work/debs/; done
# the OPC UA server is compiled, outside of the source folder
O=/tmp/pfc200-opcua; rm -rf $O; mkdir -p $O; cp -r packages/pfc200-opcua/DEBIAN packages/pfc200-opcua/usr $O/; install -d $O/usr/lib/pfc200-opcua
arm-linux-gnueabihf-gcc -O2 -Wall -Wextra -Werror -s -o $O/usr/lib/pfc200-opcua/pfc200-opcua-server packages/pfc200-opcua/src/pfc200-opcua-server.c -lopen62541
dpkg-deb --root-owner-group -b $O /work/debs/
R=/work/repo; mkdir -p $R/pool $R/dists/trixie/main/binary-armhf
cp -u /work/debs/*.deb $R/pool/
if ! gpg --batch -K pfc200-apt >/dev/null 2>&1; then
  gpg --batch --quiet --passphrase '' --quick-gen-key pfc200-apt ed25519 sign never
fi
gpg --batch --yes --export -o $R/pfc200.gpg pfc200-apt
cd $R
apt-ftparchive --arch armhf packages pool > dists/trixie/main/binary-armhf/Packages
gzip -9nkf dists/trixie/main/binary-armhf/Packages
apt-ftparchive -o APT::FTPArchive::Release::Origin=PFC200 -o APT::FTPArchive::Release::Label=PFC200 \
  -o APT::FTPArchive::Release::Suite=trixie -o APT::FTPArchive::Release::Codename=trixie \
  -o APT::FTPArchive::Release::Architectures=armhf -o APT::FTPArchive::Release::Components=main release dists/trixie > /tmp/Release
cp /tmp/Release dists/trixie/Release
gpg --batch --yes -u pfc200-apt --clearsign -o dists/trixie/InRelease dists/trixie/Release
gpg --batch --yes -u pfc200-apt -abs -o dists/trixie/Release.gpg dists/trixie/Release
