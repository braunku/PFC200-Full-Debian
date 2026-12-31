#!/usr/bin/env bash
# Collect read-only device info: raw -> docs/device/raw (gitignored), redacted -> docs/device
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd); cd "$root"
mkdir -p docs/device/raw
scripts/pfc-ssh 'sh -s' < scripts/survey-remote.sh > docs/device/raw/all.txt
scripts/pfc-ssh 'cat /sys/firmware/fdt' </dev/null > docs/device/raw/live.dtb
awk '/^@@FILE /{f="docs/device/raw/"$2; printf "" >f; next} f{print >f}' docs/device/raw/all.txt
for f in docs/device/raw/0*.txt; do scripts/redact < "$f" > "docs/device/$(basename "$f")"; done
