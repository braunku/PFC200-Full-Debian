#!/bin/bash
# mmdebstrap customize hook: $1 is the new root filesystem.
set -euo pipefail
R=$1; . /src/versions.env
echo pfc200 > "$R/etc/hostname"
printf '127.0.0.1\tlocalhost\n::1\tlocalhost ip6-localhost ip6-loopback\n' > "$R/etc/hosts"
printf '/dev/mmcblk0p2 / ext4 defaults,noatime 0 1\n' > "$R/etc/fstab"
echo 'LANG=C.UTF-8' > "$R/etc/default/locale"
# normal Debian mirrors on the device, not the build snapshot
rm -f "$R"/etc/apt/sources.list.d/*.list; : > "$R/etc/apt/sources.list"
cat > "$R/etc/apt/sources.list.d/debian.sources" <<E
Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: http://security.debian.org/debian-security
Suites: trixie-security
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
E
install -Dm644 /work/repo/pfc200.gpg "$R/etc/apt/keyrings/pfc200.gpg"
[ -z "${APT_REPO_URL:-}" ] ||
  printf 'Types: deb\nURIs: %s\nSuites: trixie\nComponents: main\nSigned-By: /etc/apt/keyrings/pfc200.gpg\n' "$APT_REPO_URL" > "$R/etc/apt/sources.list.d/pfc200.sources"
ln -sf ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"
if [ -n "${PFC_LOGIN_USER:-}" ]; then
  chroot "$R" useradd -m -s /bin/bash -G sudo,adm,dialout,i2c "$PFC_LOGIN_USER"
  echo "$PFC_LOGIN_USER ALL=(ALL) NOPASSWD: ALL" > "$R/etc/sudoers.d/pfc200"; chmod 440 "$R/etc/sudoers.d/pfc200"
  if [ -n "${PFC_SSH_PUBKEY:-}" ]; then
    chroot "$R" install -d -m700 -o "$PFC_LOGIN_USER" -g "$PFC_LOGIN_USER" "/home/$PFC_LOGIN_USER/.ssh"
    printf '%s\n' "$PFC_SSH_PUBKEY" > "$R/home/$PFC_LOGIN_USER/.ssh/authorized_keys"
    chroot "$R" chown "$PFC_LOGIN_USER:$PFC_LOGIN_USER" "/home/$PFC_LOGIN_USER/.ssh/authorized_keys"; chmod 600 "$R/home/$PFC_LOGIN_USER/.ssh/authorized_keys"
  fi
  if [ -n "${PFC_PASSWORD_HASH:-}" ]; then
    printf '%s:%s\n' "$PFC_LOGIN_USER" "$PFC_PASSWORD_HASH" | chroot "$R" chpasswd -e
  else
    printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' > "$R/etc/ssh/sshd_config.d/pfc200-keyonly.conf"
  fi
else
  # public image: pfc200-firstboot creates the login from the installer's settings
  printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' > "$R/etc/ssh/sshd_config.d/pfc200-keyonly.conf"
fi
chroot "$R" passwd -l root >/dev/null
chroot "$R" systemctl enable systemd-networkd systemd-resolved systemd-timesyncd ssh pfc200-firstboot pfc200-mac pfc200-serial pfc200-led-ready pfc200-kbus pfc200-iod pfc200-web 2>/dev/null
# the MQTT broker is switched on in the web page
chroot "$R" systemctl disable mosquitto 2>/dev/null
# made on first boot
rm -f "$R"/etc/ssh/ssh_host_*; : > "$R/etc/machine-id"; rm -f "$R/var/lib/systemd/random-seed"
chroot "$R" /usr/sbin/pfc200-update-boot
