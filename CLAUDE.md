# PFC200 Full Debian

Debian 13 armhf for the WAGO PFC200 G2 750-8212. Only this model; never mix in files of other models.

## Commands
- `./build.sh` builds everything in a container; `test/check-image.sh` checks the result
- `test/io-service.py` tests the Modbus server and manual mode on the PC with simulated modules
- `scripts/pfc-ssh 'cmd' </dev/null` runs a command on the test device (credentials in `.env`)
- After changing `kernel/`, raise `PFC_KERNEL_REVISION` in `versions.env`; after changing `packages/`, raise that package's version
- Personal settings (`APT_REPO_URL`, login) go in `local.env`, which is not in git. The repository is public.

## Safety rules
- Never write to, erase or rename anything on internal storage or the MLO without explicit approval for that step.
- Never run `dd` against a host disk. Give the user the command.
- On the stock system: read only. Ask before writing files, changing settings, installing, stopping services or rebooting.
- No reboot into a custom image before there is a verified backup, a tested recovery card, and nothing wired to the controller.
- Preserve MAC addresses and factory data. Do not guess pinmux, DDR timings, regulators or offsets: cite the source file.
- Never put the password, device backups, serial numbers or WAGO binaries in git, logs or the image.
- If login fails, stop and say so. No password guessing, no network scans.

## Services on the controller
- `pfc200-iod` (package `pfc200-kbus`) is the only program that uses `/dev/kbus0`. Others go through its socket `/run/pfc200-iod.sock`.
  `kbus_map.py` turns bus frames into the process image; it was compared with WAGO's library, see docs/WEB.md.
- `pfc200-web` runs as root on port 80. No default password. Text from the system goes into the page with `textContent`, never as HTML.
- `pfc200-copy-to-flash` writes the internal storage: never run it on a real controller without approval. Test it with a loop device (`PFC200_TEST_FLASH`).

## Hardware facts (sources in docs/BOOT.md)
- AM335x, 512 MB RAM, 4 GB eMMC = `mmcblk1`, SD = `mmcblk0`, no USB
- The ROM loads MLO from eMMC; the factory barebox then prefers a boot entry on the SD card's second partition:
  `/boot/sd/loader/entries/PFC-750-821x-000c.conf`. It reads ext4 without replaying the journal.
- barebox starts the SoC watchdog; systemd must feed `/dev/watchdog0` within about 30 s
- Service port = `ttyS0` 115200 8N1 (stock: `ttyO0`), RS-232/485 = `ttyS1`, X1/X2 = `ethX1`/`ethX2` behind a KSZ8863 switch
