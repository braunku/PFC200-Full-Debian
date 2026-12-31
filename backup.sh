#!/bin/bash
# Full dump of the PFC200's internal storage and EEPROM to this PC. Reads only; nothing is written on the device.
# Usage: ./backup.sh [target folder]   (default ~/pfc200-backup/<date>)
# The dump holds the device's keys and serial data: keep it private, never commit it.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"; umask 077
OUT=${1:-$HOME/pfc200-backup/$(date +%Y%m%d-%H%M%S)}
case $(readlink -m "$OUT")/ in "$PWD"/*) echo "Choose a folder outside the project." >&2; exit 1;; esac
[ ! -e "$OUT" ] || { echo "$OUT already exists" >&2; exit 1; }
R() { scripts/pfc-ssh "$1" </dev/null; }
R 'tr "\0" "\n" < /proc/device-tree/compatible' | grep -qx 'wago,am335x-pfc-750_821x-000c' || { echo "This is not a 750-8212 G2, or it cannot be reached." >&2; exit 1; }
mkdir -p "$OUT"
size=$(R 'cat /sys/block/mmcblk1/size'); size=$((size * 512))
[ "$(df --output=avail -B1 "$OUT" | tail -1)" -gt $((size + 100000000)) ] || { echo "Not enough space in $OUT" >&2; exit 1; }
# The device hashes exactly the bytes it sends, so the copy can be checked even while it is running.
pull() { # source file
  echo "reading $1"
  R "{ cat '$1' | tee /dev/fd/3 | sha256sum >&2; } 3>&1" > "$OUT/$2" 2> "$OUT/$2.err"
  local want have; want=$(grep -oE '^[0-9a-f]{64}' "$OUT/$2.err" | tail -1); have=$(sha256sum < "$OUT/$2" | cut -c1-64)
  [ -n "$want" ] && [ "$want" = "$have" ] || { echo "FAILED: $2 does not match what the device sent" >&2; exit 1; }
  echo "$have  $2" >> "$OUT/SHA256SUMS"
}
pull /dev/mmcblk1 emmc.img
[ "$(stat -c %s "$OUT/emmc.img")" = "$size" ] || { echo "FAILED: emmc.img has the wrong size" >&2; exit 1; }
pull /dev/mmcblk1boot0 emmc-boot0.img
pull /dev/mmcblk1boot1 emmc-boot1.img
E=$(R 'ls /sys/bus/i2c/devices/*-0054/eeprom'); pull "$E" eeprom.bin
[ "$(stat -c %s "$OUT/eeprom.bin")" = 65536 ] || { echo "FAILED: eeprom.bin has the wrong size" >&2; exit 1; }
# Independent look at the content
( cd "$OUT"; sha256sum --quiet -c SHA256SUMS )
sfdisk -d "$OUT/emmc.img" > "$OUT/partitions.txt"
live=$(R 'for p in /sys/block/mmcblk1/mmcblk1p*; do echo "$(cat $p/partition) $(cat $p/start) $(cat $p/size)"; done' | sort -n)
dump=$(sed -nE 's/^.*emmc\.img([0-9]+) : start= *([0-9]+), size= *([0-9]+).*/\1 \2 \3/p' "$OUT/partitions.txt" | sort -n)
# an extended partition shows up as 1 KiB in the kernel, so only compare starts
[ "$(cut -d' ' -f1,2 <<< "$live")" = "$(cut -d' ' -f1,2 <<< "$dump")" ] || { echo "FAILED: partition table differs from the device" >&2; exit 1; }
s=$(awk '$1==1{print $2}' <<< "$dump")
mdir -b -i "$OUT/emmc.img@@$((s * 512))" ::/ > "$OUT/boot-files.txt"
grep -qi '/mlo$' "$OUT/boot-files.txt" && grep -qi 'barebox' "$OUT/boot-files.txt" || { echo "FAILED: MLO or barebox missing in the dump" >&2; exit 1; }
date -Is > "$OUT/VERIFIED"
echo "Backup complete and verified: $OUT"
echo "Copy it to a second disk as well."
