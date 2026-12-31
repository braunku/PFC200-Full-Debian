#!/bin/bash
# Run on the PFC200 under Debian: sudo ./on-device.sh   Prints PASS/FAIL per requirement.
# Changes nothing permanent; installs the package "hello" if it is missing.
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 2; }
bad=0; t() { local n=$1; shift; if "$@" >/tmp/t.log 2>&1; then echo "PASS  $n"; else echo "FAIL  $n"; tail -3 /tmp/t.log | sed 's/^/      /'; bad=1; fi; }
m() { echo "LOOK  $1"; }
s() { bash -c "$1"; }
t "board is a 750-8212 G2" s 'tr "\0" "\n" < /proc/device-tree/compatible | grep -qx wago,am335x-pfc-750_821x-000c'
t "1 Debian 13 armhf" s '[ "$(dpkg --print-architecture)" = armhf ] && grep -q ^13 /etc/debian_version'
t "1 apt update" apt-get update -o APT::Update::Error-Mode=any
t "1 apt install" apt-get install -y hello
t "1 apt upgrade (simulated)" apt-get -s upgrade
t "2 tools" s 'for c in python3 pip3 gcc g++ make git gdb sudo; do $c --version || exit 1; done; python3 -m venv --help'
t "2 gcc hello world" s 'd=$(mktemp -d); echo "int main(){return 0;}" > $d/a.c; gcc -o $d/a $d/a.c && $d/a'
t "3 no RAUC" s '! command -v rauc'
t "4 kernel is not PREEMPT_RT" s '! uname -v | grep -q PREEMPT_RT && uname -r | grep -q pfc200'
t "5 no WAGO userspace" s '! dpkg-query -W -f "\${Package}\n" | grep -iE "wago|codesys|wbm"'
for p in ethX1 ethX2; do t "6 $p present and up" s "ip link show $p | grep -q '[<,]UP'"; t "6 $p has link and an IPv4 address (cable in, DHCP)" s "[ \$(cat /sys/class/net/$p/carrier) = 1 ] && ip -4 addr show $p | grep -q inet"; done
t "6 X1 and X2 have different MACs" s '[ "$(cat /sys/class/net/ethX1/address)" != "$(cat /sys/class/net/ethX2/address)" ]'
t "6 serial console" s 'systemctl is-active serial-getty@ttyS0'
t "6 SD card is root" s 'findmnt -no SOURCE / | grep -q mmcblk0p2'
t "6 internal storage readable" dd if=/dev/mmcblk1 of=/dev/null bs=1M count=4
t "6 RTC readable" hwclock -r
t "6 battery-backed clock is rtc0" s 'cat /sys/class/rtc/rtc0/name | grep -qiE "rs5c|r2221"'
t "6 SoC watchdog fed by systemd" s '[ "$(cat /sys/class/watchdog/watchdog0/state)" = active ] && systemctl show -p RuntimeWatchdogUSec | grep -q 20s'
t "6 LEDs" s 'pfc200-led u7 green && pfc200-led u7 red && pfc200-led u7 off'
t "6 RS-232 mode" s 'pfc200-serial-mode rs232 | grep -qx rs232'
t "6 RS-485 mode" s 'pfc200-serial-mode rs485 | grep -qx rs485; r=$?; pfc200-serial-mode rs232; exit $r'
t "7 first boot finished" test -e /var/lib/pfc200/firstboot-done
t "7 root filesystem fills the card" s '[ $(( $(cat /sys/block/mmcblk0/size) - $(cat /sys/block/mmcblk0/mmcblk0p2/start) - $(cat /sys/block/mmcblk0/mmcblk0p2/size) )) -lt 8192 ]'
t "7 SSH host keys" s 'ls /etc/ssh/ssh_host_ed25519_key'
t "7 no passwords set" s '! awk -F: "\$2 !~ /^[!*]/" /etc/shadow | grep .'
t "web page answers on port 80" s 'curl -fsS -m 10 http://localhost/ | grep -q app.js'
t "web page wants a login" s '[ "$(curl -s -m 10 -o /dev/null -w "%{http_code}" http://localhost/api/status)" = 401 ]'
if [ -s /var/lib/pfc200-kbus/XE164L3.bin ]; then t "I/O bus running" s 'python3 -c "
import json,socket
s=socket.socket(socket.AF_UNIX); s.connect(\"/run/pfc200-iod.sock\"); f=s.makefile(\"rw\"); f.write(json.dumps({\"op\":\"status\"})+chr(10)); f.flush()
d=json.loads(f.readline()); print(d[\"error\"]); exit(not d[\"running\"])"'
else m "I/O bus: the XE164 files are not installed"; fi
t "no failed units" s '! systemctl --failed --no-legend | grep .'
m "USB: this model has none"
m "RS-232/485 data needs a second device on the connector; the mode switch alone proves only the setting"
m "watchdog reset: 'echo c > /proc/sysrq-trigger' must restart the controller within about 30 s"
exit $bad
