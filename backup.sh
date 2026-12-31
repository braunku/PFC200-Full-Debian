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
CH=8  # MiB per checked block
pull() { # source file: copy, then let the device hash every block and compare
  local n tries bad i
  echo "$(date +%T) copying $1"
  R "dd if='$1' bs=1M 2>/dev/null" > "$OUT/$2"
  n=$(( ($(stat -c %s "$OUT/$2") + CH * 1048576 - 1) / (CH * 1048576) ))
  echo "$(date +%T) checking $n blocks against the device"
  R "i=0; while [ \$i -lt $n ]; do dd if='$1' bs=1M count=$CH skip=\$((i * $CH)) 2>/dev/null | sha256sum | cut -c1-64; i=\$((i + 1)); done" > "$OUT/$2.device-blocks"
  [ "$(wc -l < "$OUT/$2.device-blocks")" = "$n" ] || { echo "FAILED: the device did not hash all blocks" >&2; exit 1; }
  hash1() { dd if="$OUT/$2" bs=1M count=$CH skip=$(($1 * CH)) status=none | sha256sum | cut -c1-64; }
  bad=$(paste -d' ' "$OUT/$2.device-blocks" <(for ((i = 0; i < n; i++)); do hash1 $i "$2"; done) | awk '$1 != $2 {print NR - 1}')
  # Mounted filesystems change while the device runs: fetch those blocks again until copy and device agree.
  for i in $bad; do
    for tries in 1 2 3 4 5 6; do
      R "dd if='$1' bs=1M count=$CH skip=$((i * CH)) 2>/dev/null" | dd of="$OUT/$2" bs=1M seek=$((i * CH)) conv=notrunc iflag=fullblock status=none
      [ "$(R "dd if='$1' bs=1M count=$CH skip=$((i * CH)) 2>/dev/null | sha256sum" | cut -c1-64)" != "$(hash1 $i "$2")" ] || { echo "  block $i changed meanwhile, fetched again, matches"; continue 2; }
    done
    echo "FAILED: block $i ($((i * CH)) MiB) of $1 keeps differing" >&2; exit 1
  done
  ( cd "$OUT"; sha256sum "$2" >> SHA256SUMS )
}
pull /dev/mmcblk1 emmc.img
[ "$(stat -c %s "$OUT/emmc.img")" = "$size" ] || { echo "FAILED: emmc.img has the wrong size" >&2; exit 1; }
pull /dev/mmcblk1boot0 emmc-boot0.img
pull /dev/mmcblk1boot1 emmc-boot1.img
# The EEPROM arrives in 4 KiB pieces, so it is copied and hashed whole instead of in blocks.
E=$(R 'ls /sys/bus/i2c/devices/*-0054/eeprom'); echo "$(date +%T) copying $E"
R "cat '$E'" > "$OUT/eeprom.bin"
[ "$(R "cat '$E' | sha256sum" | cut -c1-64)" = "$(sha256sum < "$OUT/eeprom.bin" | cut -c1-64)" ] || { echo "FAILED: eeprom.bin differs from the device" >&2; exit 1; }
( cd "$OUT"; sha256sum eeprom.bin >> SHA256SUMS )
[ "$(stat -c %s "$OUT/eeprom.bin")" = 65536 ] || { echo "FAILED: eeprom.bin has the wrong size" >&2; exit 1; }
# Independent look at the content
( cd "$OUT"; sha256sum --quiet -c SHA256SUMS )
sfdisk -d "$OUT/emmc.img" > "$OUT/partitions.txt"
live=$(R 'for p in /sys/block/mmcblk1/mmcblk1p*; do echo "$(cat $p/partition) $(cat $p/start) $(cat $p/size)"; done' | sort -n)
dump=$(sed -nE 's/^.*emmc\.img([0-9]+) : start= *([0-9]+), size= *([0-9]+).*/\1 \2 \3/p' "$OUT/partitions.txt" | sort -n)
# an extended partition shows up as 1 KiB in the kernel, so only compare starts
[ "$(cut -d' ' -f1,2 <<< "$live")" = "$(cut -d' ' -f1,2 <<< "$dump")" ] || { echo "FAILED: partition table differs from the device" >&2; exit 1; }
s=$(awk '$1==1{print $2}' <<< "$dump")
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$OUT:/b:ro" pfc200-build mdir -b -i "/b/emmc.img@@$((s * 512))" ::/ > "$OUT/boot-files.txt"
grep -qi '/mlo$' "$OUT/boot-files.txt" && grep -qi 'barebox' "$OUT/boot-files.txt" || { echo "FAILED: MLO or barebox missing in the dump" >&2; exit 1; }
date -Is > "$OUT/VERIFIED"
echo "Backup complete and verified: $OUT"
echo "Copy it to a second disk as well."
