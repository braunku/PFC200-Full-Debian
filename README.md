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

## Not working yet
KBUS (the I/O module bus) has no driver in this kernel yet.

## Licences
Kernel patches 1 to 6 and 8 are derived from WAGO's published GPL-2.0 kernel (`w05.08.01`); all kernel patches are GPL-2.0.
Debian packages keep their own licences. No WAGO binaries are included.
