#!/bin/bash
# Checks the finished image without hardware. Run from the project: test/check-image.sh
# PFC_GENERIC=1 checks the public image in out/release.
# It cannot show that the image boots on a PFC200.
set -euo pipefail
if [ $# = 0 ]; then
  cd "$(dirname "$(readlink -f "$0")")/.."
  exec docker run --rm --privileged -e GENERIC="${PFC_GENERIC:-}" -v "$PWD/out${PFC_GENERIC:+/release}:/out:ro" -v "$PWD/build/work/repo:/repo:ro" -v "$PWD/test:/test:ro" pfc200-build /test/check-image.sh outer
fi
I=/out/pfc200-750-8212-debian13.img
bad=0; ok() { echo "PASS  $1"; }; no() { echo "FAIL  $1"; bad=1; }
t() { local n=$1; shift; if "$@" >/tmp/t.log 2>&1; then ok "$n"; else no "$n"; tail -5 /tmp/t.log | sed 's/^/      /'; fi; }
if [ "$1" = outer ]; then
  t "checksum matches" sh -c 'cd /out && sha256sum -c *.sha256'
  sfdisk -d $I | sed 's/^/      /'
  t "p1 is FAT at 4 MiB, bootable" sh -c "sfdisk -d $I | grep -qE 'img1 .*start= *8192,.*type=c, bootable'"
  t "p2 is Linux at 20 MiB" sh -c "sfdisk -d $I | grep -qE 'img2 .*start= *40960,.*type=83'"
  t "p1 has only readme and settings (nothing barebox acts on)" sh -c "[ \"\$(mdir -b -i $I@@4M ::/ | LC_ALL=C sort | tr '\n' ' ')\" = '::/README.txt ::/pfc200.conf ' ]"
  dd if=$I of=/tmp/p2 bs=1M skip=20 count=$(( $(sfdisk -d $I | sed -n 's/.*img2.*size= *\([0-9]*\).*/\1/p') / 2048 )) conv=sparse status=none
  t "p2 filesystem is clean" e2fsck -fn /tmp/p2
  t "p2 has no ext4 features unknown to barebox" sh -c "! dumpe2fs -h /tmp/p2 2>/dev/null | grep Features | grep -qE 'metadata_csum_seed|orphan_file|64bit'"
  D() { debugfs -R "$1" /tmp/p2 2>/dev/null; }
  E=/boot/sd/loader/entries; D "cat $E/PFC-750-821x-000c.conf" > /tmp/entry; sed 's/^/      /' /tmp/entry
  for k in linux devicetree; do
    f=$(realpath -m "$E/$(awk -v k=$k '$1==k{print $2}' /tmp/entry)"); D "dump $f /tmp/$k" || true
    t "$k exists: $f" test -s /tmp/$k
  done
  t "kernel is an ARM zImage" sh -c "file -b /tmp/linux | grep -q 'ARM boot executable zImage'"
  t "DTB is for the 750-8212 G2" sh -c "fdtget /tmp/devicetree / compatible | grep -q '^wago,am335x-pfc-750_821x-000c '"
  t "DTB console and card aliases" sh -c "fdtget /tmp/devicetree /aliases mmc0 && fdtget /tmp/devicetree /aliases serial0"
  mkdir /tmp/x; debugfs -R "rdump /etc/shadow /tmp/x" /tmp/p2 2>/dev/null; debugfs -R "ls -p /etc/ssh" /tmp/p2 2>/dev/null > /tmp/sshls
  t "no account has a password" sh -c "! awk -F: '\$2 !~ /^[!*]/' /tmp/x/shadow | grep ."
  if [ -n "${GENERIC:-}" ]; then
    debugfs -R "rdump /etc/passwd /tmp/x" /tmp/p2 2>/dev/null; debugfs -R "ls -p /home" /tmp/p2 2>/dev/null > /tmp/homels; debugfs -R "ls -p /etc/apt/sources.list.d" /tmp/p2 2>/dev/null > /tmp/aptls
    t "public image: no login, home folder or private package address" sh -c "! awk -F: '\$3 >= 1000 && \$3 < 60000' /tmp/x/passwd | grep . && ! cut -d/ -f6 /tmp/homels | grep -v '^\.*$' && ! grep pfc200.sources /tmp/aptls"
  fi
  t "no SSH host keys in the image" sh -c "! grep ssh_host_ /tmp/sshls"
  echo root:100000:65536 | tee /etc/subuid > /etc/subgid
  chmod 644 /tmp/p2; mkdir -m 777 /tmp/ns
  unshare --user --map-root-user --map-auto --mount --pid --fork --mount-proc "$0" inner || bad=1
  exit $bad
fi
# --- inside a private namespace, on a copy of the root filesystem, ARM code under qemu
mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
printf '%s' ':qemu-arm:M::\x7fELF\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x28\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/usr/bin/qemu-arm:F' > /proc/sys/fs/binfmt_misc/register
mount -t tmpfs none /tmp/ns; R=/tmp/ns/r; mkdir $R
debugfs -R "rdump / $R" /tmp/p2 >/dev/null 2>&1
mount -t proc proc $R/proc; for d in null zero urandom random tty; do : > $R/dev/$d; mount --bind /dev/$d $R/dev/$d; done
rm -f $R/etc/resolv.conf; cat /etc/resolv.conf > $R/etc/resolv.conf
mkdir $R/repo; mount --rbind /repo $R/repo; printf 'Types: deb\nURIs: copy:/repo\nSuites: trixie\nComponents: main\nSigned-By: /etc/apt/keyrings/pfc200.gpg\n' > $R/etc/apt/sources.list.d/pfc200.sources
C="chroot $R env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive"
A="apt-get -o APT::Sandbox::User=root"
t "Debian 13 armhf" sh -c "[ \"\$($C dpkg --print-architecture)\" = armhf ] && grep -q '^13' $R/etc/debian_version"
t "apt update, official mirrors and our signed repository" sh -c "$C $A update -o APT::Update::Error-Mode=any"
t "apt install (package 'hello') and run it" sh -c "$C $A install -y hello && $C hello"
t "apt upgrade" sh -c "$C $A -y upgrade"
t "kernel comes from our repository" sh -c "$C apt-cache policy linux-image-pfc200 | grep -q 'copy:/repo\|/repo trixie'"
printf '#include <stdio.h>\nint main(void){puts("hello world");return 0;}\n' > $R/root/h.c
printf '#include <iostream>\nint main(){std::cout<<"hello c++\\n";}\n' > $R/root/h.cc
t "gcc compiles and runs hello world" sh -c "$C gcc -o /root/h /root/h.c && $C /root/h | grep -qx 'hello world'"
t "g++ compiles and runs" sh -c "$C g++ -o /root/hh /root/h.cc && $C /root/hh | grep -q 'hello c++'"
for c in python3 pip3 git gdb make sudo; do t "$c runs" $C $c --version; done
t "python venv" $C python3 -m venv /root/v
t "sshd configuration" sh -c "mkdir -p $R/run/sshd; $C ssh-keygen -A && $C sshd -T | grep -qx 'passwordauthentication no' && $C sshd -T | grep -qx 'permitrootlogin no'"
t "units enabled" sh -c "$C systemctl is-enabled ssh systemd-networkd systemd-resolved pfc200-firstboot pfc200-mac pfc200-serial pfc200-led-ready pfc200-kbus pfc200-iod pfc200-web"
t "unit files valid" sh -c "$C systemd-analyze verify --man=no pfc200-firstboot.service pfc200-mac.service pfc200-serial.service pfc200-led-ready.service pfc200-kbus.service pfc200-iod.service pfc200-web.service pfc200-mqtt.service pfc200-opcua.service pfc200-syslog.service pfc200-data.service"
t "MQTT is installed and off" sh -c "$C python3 -I -c 'import pfc200web.mqtt, pfc200web.broker' && $C test -x /usr/sbin/mosquitto && [ \"\$($C systemctl is-enabled mosquitto)\" = disabled ] && [ \"\$($C systemctl is-enabled pfc200-mqtt)\" = disabled ] && ! ls $R/etc/mosquitto/conf.d/*.conf"
t "syslog is installed and off, no journal port" sh -c "$C python3 -I -c 'import pfc200web.forward, pfc200web.journal, pfc200web.sparkplug' && $C test -x /usr/lib/systemd/systemd-journal-remote && ! $C systemctl is-enabled pfc200-syslog && ! $C systemctl is-enabled systemd-journal-remote.socket && ! $C systemctl is-enabled systemd-journal-gatewayd.socket"
t "OPC UA and EtherNet/IP are installed and off" sh -c "$C python3 -I -c 'import pfc200web.opcua, pfc200web.eipscan, eip, pfc200panel' && ! grep -q . $R/etc/pfc200/io.json 2>/dev/null && ! $C systemctl is-enabled pfc200-opcua && ! ls $R/etc/pfc200/opcua.key"
t "the data layer is installed and off" sh -c "$C python3 -I -c 'import pfc200web.datalayer' && ! $C systemctl is-enabled pfc200-data && ! ls $R/etc/pfc200/data.json"
t "the OPC UA server program runs" sh -c "printf 'port\t14840\ngo\n' | $C /usr/lib/pfc200-opcua/pfc200-opcua-server | grep -qx ready"
t "web pages load, no password or setup code built in" sh -c "$C python3 -I -c 'import pfc200web.__main__, kbus, kbus_map' && ! ls $R/etc/pfc200/web-password $R/etc/pfc200/web-setup-code"
t "no WAGO userspace or RAUC" sh -c "! $C dpkg-query -W -f '\${Package}\n' | grep -iE 'rauc|codesys|wago|wbm'"
t "kernel is not PREEMPT_RT" sh -c "! grep -q '^CONFIG_PREEMPT_RT=y' $R/boot/config-*"
# pretend a newer kernel was installed
v=$(basename $R/usr/lib/modules/*); n=6.12.999-1-pfc200
cp $R/boot/vmlinuz-$v $R/boot/vmlinuz-$n; cp -r $R/usr/lib/linux-image-$v $R/usr/lib/linux-image-$n; mkdir $R/usr/lib/modules/$n
t "kernel hook switches to the new kernel, keeps the old" sh -c "$C run-parts --arg=$n /etc/kernel/postinst.d && grep -q vmlinuz-$n $R/boot/sd/loader/entries/*.conf && grep -q vmlinuz-$v $R/boot/sd/loader/entries/*.previous"
exit $bad
