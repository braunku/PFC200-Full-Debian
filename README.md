# PFC200 Jailbreak

Debian 13 (armhf) for one controller: the WAGO PFC200 G2 **750-8212**. It starts from an SD card and leaves the
internal storage alone. Not for other models. Not affiliated with WAGO.

    ./build.sh                 # kernel, packages, signed apt repository, SD image
    test/check-image.sh        # checks the image without hardware

Needs Docker, x86-64 and an SSH public key (`~/.ssh/pfc200.pub`, or set `PFC_SSH_PUBKEY_FILE`). The login user is your
own user name unless you set `PFC_LOGIN_USER`. Without a key or `PFC_PASSWORD_HASH` the build stops. `CPU_PERCENT`
limits the load (default 30). Result: `out/pfc200-750-8212-debian13.img` and its `.sha256`.

| Path | Content |
|---|---|
| `versions.env` | pinned base image, Debian snapshots, kernel version |
| `kernel/` | patches on Debian's `linux-source-6.12`, configuration |
| `packages/` | `pfc200-boot` (boot entry), `pfc200-base` (first boot, network, watchdog, LEDs, RS-485) |
| `backup.sh` | read-only, verified dump of the internal storage and EEPROM |
| `test/on-device.sh` | pass/fail per requirement, run on the controller |
| `docs/` | [boot chain](docs/BOOT.md), [plan](docs/PLAN.md), [first boot on hardware](docs/FIRST-BOOT.md) |

`keys/` holds the private key that signs the apt repository. It is not in git. If it is lost, controllers stop
accepting kernel updates until they get a new public key, so back it up.

## KBUS (I/O modules): experimental
Kernel driver `spi-wago-kbus` (patch 9) gives `/dev/kbus0`. `tools/kbus/` has the user space part:
`kbus_load.py <folder>` loads the bus co-processor's program into its RAM (needed after each reset),
`kbus.py` reads the module list and exchanges process data, and `walk.py <laps>` steps through 8 outputs.
The co-processor program (`XE164L1.bin` to `XE164L3.bin`) is WAGO's, from `/etc/specific` of the stock
firmware. It is not in this repository, the image or the apt repository. Nothing loads it at boot yet.
Tested with one 750-530. Bus cycles run without errors; the output LEDs still have to be confirmed by eye.

## Licences
Kernel patches 1 to 6, 8 and 9 are derived from WAGO's published GPL-2.0 kernel (`w05.08.01`); all kernel patches are GPL-2.0.
Debian packages keep their own licences. No WAGO binaries are included.
