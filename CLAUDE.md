# PFC200 Full Debian

Debian 13 armhf for the WAGO PFC200 G2 750-8212. Only this model; never mix in files of other models.

## Commands
- `./build.sh` builds everything in a container; `test/check-image.sh` checks the result
- `scripts/release.sh v1.0` builds the public image (no login in it) and `install.sh` in `out/release`; it publishes nothing. `install.sh`
  holds the checksum of exactly this image, so always upload both together
- `test/io-service.py` tests Modbus, manual mode, front panel and EtherNet/IP on the PC with simulated modules
- `test/opcua.py SERVER` tests OPC UA on the PC with asyncua; compile `packages/pfc200-opcua/src` for the PC first
- `test/sparkplug.py PROTO` and `test/logs.py` run as root in a Debian container; the first lines of each file name the packages they need
- `test/datalayer.py` tests the data layer with two simulated controllers and mosquitto, as root in a Debian container or, with `--no-eip`, on the controller
- `test/files.py` tests upload and download on the page Storage, as root in a Debian container; it makes a user
- `test/mqtt.py` tests the MQTT bridge with simulated modules; it runs on the controller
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
  docs/KBUS.md is the programming guide for the bus and must match the code. `status()` blocks the bus for 59 ms.
  `kbus_map.py` turns bus frames into the process image; it was compared with WAGO's library, see docs/WEB.md.
- `pfc200-web` runs as root on port 80. No default password. Text from the system goes into the page with `textContent`, never as HTML.
- `pfc200web/files.py` lists, reads and writes files in the home directory. The web server starts it with the rights of the normal user, never as root.
- `pfc200-mqtt` (`pfc200web/mqtt.py`) connects the I/O service to a broker; docs/MQTT.md is the API and must match. The names and rules
  that MQTT, Sparkplug B and OPC UA share are in `nodeio.Node`. `sparkplug.py` is the edge node, with its own connection and its own small protobuf code.
- `pfc200-syslog` (`pfc200web/forward.py`) sends the journal to a syslog server, without root. `journal.py` deletes entries by rewriting journal files;
  the entries must keep their sequence ID and numbers, or `journalctl` hides some of them where the clock jumped. `PFC200_JOURNAL` = other directory for tests.
- Only one writer at a time: manual mode, then the setting `writer`; `auto` = Modbus, EtherNet/IP, OPC UA, data layer, MQTT, the first that is on. MQTT, OPC UA and the data layer
  hold their outputs with a lease, so they go off when the service dies.
- `pfc200panel.py` (in `pfc200-iod`) reads the RUN/STOP switch and is the only writer of the LEDs. STOP holds services back with flag files in
  `/run/pfc200-panel`, which their units check. In remote mode STOP may only hold the outputs. docs/PANEL.md.
- `eip.py`: EtherNet/IP adapter and scanner, own implementation. Instances 101 to 109 are from the 750-341 manual. docs/ETHERNETIP.md must match.
- `pfc200-opcua` (`pfc200web/opcua.py`) decides everything; the C program `pfc200-opcua-server` only speaks the protocol, as `nobody`. docs/OPCUA.md must match.
- `pfc200-data` (`pfc200web/datalayer.py`, settings and checks in `dataconf.py`) keeps the Modbus and EtherNet/IP devices, global variables and mappings.
  Settings `/etc/pfc200/data.json`, socket `/run/pfc200-data.sock`. The web page sets the flag `data` of `pfc200-iod`. docs/DATALAYER.md must match.
- `PFC200_ETC`, `PFC200_WEB_PORT`, `PFC200_IOD_SOCKET` start a second web page for tests without touching the user's settings. A second
  `pfc200-iod` also needs `PFC200_SWITCH`, `PFC200_LEDS`, `PFC200_PANEL_RUN` and a harmless `systemctl` in `PATH`, or it switches real LEDs and services.
- `install/install.sh.in` runs on the WAGO firmware (busybox `dd`, `xz`) and may write only to the SD card. `pfc200-firstboot` creates the login
  from `/var/lib/pfc200/install/settings`, which the installer leaves on the card, and deletes that folder.
- `pfc200-copy-to-flash` writes the internal storage: never run it on a real controller without approval. Test it with a loop device (`PFC200_TEST_FLASH`).

## Hardware facts (sources in docs/BOOT.md)
- AM335x, 512 MB RAM, 4 GB eMMC = `mmcblk1`, SD = `mmcblk0`, no USB
- The ROM loads MLO from eMMC; the factory barebox then prefers a boot entry on the SD card's second partition:
  `/boot/sd/loader/entries/PFC-750-821x-000c.conf`. It reads ext4 without replaying the journal.
- barebox starts the SoC watchdog; systemd must feed `/dev/watchdog0` within about 30 s
- Service port = `ttyS0` 115200 8N1 (stock: `ttyO0`), RS-232/485 = `ttyS1`, X1/X2 = `ethX1`/`ethX2` behind a KSZ8863 switch
