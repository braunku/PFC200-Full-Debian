# Runs on the PFC via `sh -s`. READ-ONLY: no writes, mounts, or service changes.
s(){ echo "@@FILE $1"; }
r(){ echo "\$ $*"; "$@" 2>&1 || echo "[exit $?]"; echo; }
c(){ for f in "$@"; do [ -r "$f" ] && { echo "== $f"; tr '\0' '\n' <"$f"; echo; }; done; }
s 01-identity.txt; r cat /etc/os-release; r cat /etc/REVISIONS; c /proc/device-tree/model /proc/device-tree/compatible /etc/barebox-compatible-versions
for k in ORDER DESCR; do /etc/config-tools/get_typelabel_value -n $k; done
s 02-kernel.txt; r uname -a; r cat /proc/cmdline; r lsmod; r cat /proc/interrupts; r cat /proc/cpuinfo; r cat /proc/meminfo; r cat /proc/iomem; r cat /proc/misc; r cat /proc/devices
s 03-dmesg.txt; r dmesg
s 04-config.txt; if [ -r /proc/config.gz ]; then zcat /proc/config.gz; else echo "no /proc/config.gz"; fi
s 05-storage.txt; r cat /proc/partitions; r cat /proc/mtd; r cat /proc/mounts; r df -h; r blkid; r fdisk -l /dev/mmcblk1
for d in /sys/bus/mmc/devices/*; do c $d/name $d/type $d/rev $d/enhanced_area_size $d/life_time $d/pre_eol_info $d/ocr $d/manfid $d/fwrev $d/rel_sectors $d/raw_rpmb_size_mult; done
for p in /sys/class/block/mmcblk1*; do echo "$p start=$(cat $p/start 2>/dev/null) size=$(cat $p/size) ro=$(cat $p/ro)"; done; r cat /etc/fstab
s 06-boot.txt; r ls -la / /boot /boot/loader /boot/loader/entries; r rauc --version; r rauc status; r cat /etc/rauc/system.conf; r ls -la /etc/rauc; c /proc/device-tree/chosen/barebox-version /proc/device-tree/chosen/bootsource /proc/device-tree/chosen/reset-source /proc/device-tree/chosen/bootargs
r sh -c 'ls -l /dev/disk/by-*/ 2>/dev/null'; r sh -c 'command -v bareboxenv barebox-state mmc fw_printenv dt'
s 07-hw.txt; r ip addr; r ip route; r ip -d link; r cat /etc/resolv.conf; r ls -l /sys/bus/i2c/devices /sys/bus/spi/devices /sys/bus/mdio_bus/devices /sys/bus/usb/devices /sys/class/leds /sys/class/tty /sys/class/gpio /sys/class/uio /sys/class/rtc /sys/class/watchdog /sys/class/net /sys/bus/platform/drivers
for d in /sys/bus/i2c/devices/* /sys/bus/spi/devices/* /sys/bus/mdio_bus/devices/*; do echo "$d name=$(cat $d/name $d/modalias 2>/dev/null | tr '\n' ' ') drv=$(readlink $d/driver)"; done
r cat /proc/tty/drivers; r sh -c 'cat /proc/tty/driver/*'; r sh -c 'for l in /sys/class/leds/*; do echo "$l $(cat $l/brightness) $(cat $l/trigger)"; done'; r cat /sys/kernel/debug/gpio; r sh -c 'for w in /sys/class/watchdog/*; do echo $w; cat $w/identity $w/timeout $w/state $w/nowayout; done'; r sh -c 'for t in /sys/class/rtc/*; do cat $t/name $t/time $t/date; done'; r sh -c 'cat /sys/class/net/*/device/uevent; for n in /sys/class/net/*; do echo $n $(cat $n/operstate) $(cat $n/phys_port_name $n/phys_switch_id 2>/dev/null); done'
s 08-userspace.txt; r ps; r ls /etc/rc.d /etc/init.d; r ls -R /lib/modules; r ls -la /lib/firmware
