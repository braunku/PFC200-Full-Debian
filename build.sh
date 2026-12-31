#!/bin/bash
# One command: kernel, packages, signed apt repository, root filesystem, SD image.
# Settings (environment): PFC_LOGIN_USER, PFC_SSH_PUBKEY_FILE, PFC_PASSWORD_HASH (crypt format), CPU_PERCENT,
# PFC_GENERIC=1 (image without any login, for scripts/release.sh; goes to out/release),
# APT_REPO_URL (where build/work/repo will be served, for kernel updates). They can also be set in local.env (not in git).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
set -a; . ./versions.env; [ ! -r local.env ] || . ./local.env; set +a
: "${PFC_LOGIN_USER:=$(id -un)}" "${PFC_SSH_PUBKEY_FILE:=$HOME/.ssh/pfc200.pub}" "${PFC_PASSWORD_HASH:=}" "${CPU_PERCENT:=30}" "${APT_REPO_URL:=}"
PFC_SSH_PUBKEY= OUT=$PWD/out
if [ -n "${PFC_GENERIC:-}" ]; then
  # public image: nothing personal from this PC
  PFC_LOGIN_USER= PFC_SSH_PUBKEY_FILE= PFC_PASSWORD_HASH= APT_REPO_URL= OUT=$PWD/out/release
fi
if [ -r "$PFC_SSH_PUBKEY_FILE" ]; then
  PFC_SSH_PUBKEY=$(cat "$PFC_SSH_PUBKEY_FILE")
  case $PFC_SSH_PUBKEY in ssh-*|ecdsa-*|sk-*) ;; *) echo "$PFC_SSH_PUBKEY_FILE is not a public key" >&2; exit 1;; esac
fi
[ -n "$PFC_SSH_PUBKEY$PFC_PASSWORD_HASH${PFC_GENERIC:-}" ] || { echo "No login: set PFC_SSH_PUBKEY_FILE or PFC_PASSWORD_HASH." >&2; exit 1; }
[ "$PFC_LOGIN_USER" != root ] || { echo "PFC_LOGIN_USER must not be root." >&2; exit 1; }
export PFC_LOGIN_USER PFC_SSH_PUBKEY PFC_PASSWORD_HASH APT_REPO_URL
mkdir -p build/work "$OUT" keys; chmod 700 keys
T=pfc200-build
docker build -q -t $T --build-arg BASE_IMAGE --build-arg SNAPSHOT_DEBIAN --build-arg SNAPSHOT_SECURITY \
  --build-arg KERNEL_DEB_VERSION --build-arg KERNEL_ABI docker
# only these paths are visible to the build, so .env never is
V=(); for p in versions.env kernel scripts packages rootfs image; do V+=(-v "$PWD/$p:/src/$p:ro"); done
run() { docker run --rm --cpu-period 20000 --cpu-quota $((20000 * $(nproc) * CPU_PERCENT / 100)) "${V[@]}" -v "$PWD/build/work:/work" "$@"; }
me=(-u "$(id -u):$(id -g)" -e HOME=/tmp)
step() { echo "=== $1 ($(date +%T))"; }
step kernel;     run "${me[@]}" $T /src/scripts/build-kernel.sh
step packages;   run "${me[@]}" -v "$PWD/keys:/keys" $T /src/scripts/build-repo.sh
step rootfs;     run --privileged -e PFC_LOGIN_USER -e PFC_SSH_PUBKEY -e PFC_PASSWORD_HASH -e APT_REPO_URL $T /src/scripts/build-rootfs.sh
step image;      run "${me[@]}" -v "$OUT:/out" $T /src/image/build-image.sh
step done
