# PFC200 Full Debian

Debian 13 (armhf) for one controller: the WAGO PFC200 G2 **750-8212**. It starts from an SD card and leaves the
internal storage alone: take the card out and the WAGO firmware starts again. Not for other models. Not affiliated
with WAGO.

**[Install it with an SD card](docs/INSTALL.md)**. With a card in the slot, as `root` on the controller's WAGO firmware:

    wget -O /tmp/install.sh https://github.com/braunku/PFC200-Full-Debian/releases/latest/download/install.sh
    sh /tmp/install.sh

![Status page of the web interface](docs/images/web-status.png)

## Status
Runs on a real 750-8212. Experimental: do not control real equipment with it.

| Works | Not tested, or not there |
|---|---|
| Debian packages with `apt`, gcc, Python, SSH | RS-232/485 data (switching the mode works) |
| Ethernet X1 and X2, each with its own address | Restart by the watchdog after a crash |
| Serial console, SD card, internal storage, clock, LEDs | Input, analog and special I/O modules |
| [Web pages](docs/WEB.md) on port 80: status, settings, logs with syslog server, shell | Modbus RTU with a real device |
| [RUN/STOP switch and USR LEDs](docs/PANEL.md) | [EtherNet/IP adapter](docs/ETHERNETIP.md) with a real PLC; it works with our own scanner |
| [Data layer](docs/DATALAYER.md): Modbus TCP/RTU and EtherNet/IP devices all the time, global variables, mappings, MQTT; tested with simulated devices | The data layer with devices of other makers |
| I/O modules: web page, [MQTT](docs/MQTT.md) with [Sparkplug B](docs/MQTT.md#sparkplug-b), [OPC UA](docs/OPCUA.md), Modbus TCP server, Python; tested with one 750-530 | Starting from the internal storage; the copy was tested on a disk image only |

There is no CODESYS runtime: this replaces the WAGO software.

## Build
    ./build.sh                 # kernel, packages, signed apt repository, SD image
    test/check-image.sh        # checks the image without hardware

Needs Docker, x86-64 and an SSH public key (`~/.ssh/pfc200.pub`, or set `PFC_SSH_PUBKEY_FILE`). The login user is your
own user name unless you set `PFC_LOGIN_USER`. Settings can also go into `local.env`.
Without a key or `PFC_PASSWORD_HASH` the build stops. `CPU_PERCENT`
limits the load (default 30). Result: `out/pfc200-750-8212-debian13.img` and its `.sha256`.

| Path | Content |
|---|---|
| `versions.env` | pinned base image, Debian snapshots, kernel version |
| `kernel/` | patches on Debian's `linux-source-6.12`, configuration |
| `packages/` | `pfc200-boot` (boot entry), `pfc200-base` (first boot, network, watchdog, LEDs, RS-485), `pfc200-kbus` (I/O modules, front panel, Modbus server, EtherNet/IP), `pfc200-web` (web pages, MQTT, OPC UA, data layer), `pfc200-opcua` (OPC UA server program) |
| `install/install.sh.in` | the installer that runs on the WAGO firmware |
| `scripts/release.sh` | builds the public image and `install.sh` for a GitHub release, in `out/release` |
| `backup.sh` | read-only, verified dump of the internal storage and EEPROM |
| `test/on-device.sh` | pass/fail per requirement, run on the controller |
| `test/io-service.py` | Modbus server, manual mode, front panel and EtherNet/IP with simulated modules, run on the PC |
| `test/opcua.py` | OPC UA with simulated modules, run on the PC |
| `test/datalayer.py` | devices, mappings and MQTT of the data layer with simulated modules, run in a Debian container or on the controller |
| `test/sparkplug.py` | Sparkplug B with simulated modules, run on the PC |
| `test/logs.py` | deleting log entries and the syslog connection, run in a Debian container |
| `test/files.py` | upload and download of files, run in a Debian container |
| `test/mqtt.py` | MQTT with simulated modules, run on the controller |
| `docs/` | [**install guide**](docs/INSTALL.md), [web pages](docs/WEB.md), [data layer](docs/DATALAYER.md), [front panel](docs/PANEL.md), [MQTT](docs/MQTT.md), [OPC UA](docs/OPCUA.md), [EtherNet/IP](docs/ETHERNETIP.md), [**KBUS programming guide**](docs/KBUS.md), [back to WAGO](docs/RECOVERY.md), [boot chain](docs/BOOT.md), [plan](docs/PLAN.md) |

`keys/` holds the private key that signs the apt repository. It is not in git. If it is lost, controllers stop
accepting kernel updates until they get a new public key, so back it up.

## KBUS (I/O modules)
The package `pfc200-kbus` starts the I/O module bus at boot. The service `pfc200-iod` then keeps it running and serves the
[web page and Modbus](docs/WEB.md), [EtherNet/IP](docs/ETHERNETIP.md), [OPC UA](docs/OPCUA.md) and [MQTT](docs/MQTT.md). To use the bus from your own Python program instead (`import kbus`, as root), stop
that service. The [KBUS programming guide](docs/KBUS.md) explains this for developers and coding assistants. `kbus-walk` switches all digital outputs on one after another. The kernel part is `spi-wago-kbus` (patch 9).

The bus co-processor needs WAGO's program in its RAM after every reset. It is not in this repository, the
image or the apt repository. Copy `XE164L1.bin` to `XE164L3.bin` from `/etc/specific` of the stock firmware to
`/var/lib/pfc200-kbus/` (root only), then run `systemctl start pfc200-kbus`. Without them the service does nothing.

`pfc200-iod` switches all outputs off when it is stopped. What outputs do when it crashes is untested.

## Licences
This project is licensed under the GNU General Public License, version 2 only (GPL-2.0-only); see [LICENSE](LICENSE).
Kernel patches 1 to 6, 8 and 9 are derived from WAGO's published GPL-2.0 kernel (`w05.08.01`); all kernel patches are GPL-2.0.
Debian packages keep their own licences. No WAGO binaries are included.
The OPC UA server is linked with [open62541](https://www.open62541.org) (MPL-2.0) from Debian's package; it is not included here.
The terminal in the web page is [xterm.js](https://xtermjs.org) (MIT). The module pictures and the module list come from
[python-modbus-tester](https://github.com/braunku/python-modbus-tester) (MIT). WAGO and the WAGO logo are trademarks of WAGO;
the logo ([from Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Wago-logo.png)) is only the default picture of the web page
and can be replaced there.
