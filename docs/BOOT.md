# How the WAGO 750-8212 boots

Findings for one device: **750-8212/0000-0100, PFC200 G2 2ETH RS**, AM335x ES2.1, 512 MB RAM,
4 GB eMMC, firmware 04.09.01 (FW31). Device output is in `docs/device/` (redacted).

Source prefixes used below (all under the gitignored `vendor/`):

| Prefix | What it is |
|---|---|
| `sdk:` | WAGO/pfc-firmware-sdk-G2, tag `FW30-V04.08.09` |
| `bb:` | WAGO barebox `2021.10.0-w04.03.04_15`, from `sdk:ptxproj/src/` |
| `k66:` | WAGO kernel `6.6.94-rt56-w05.08.01`, from `sdk:ptxproj/src/` (Git LFS) |
| `k612:` | kernel.org 6.12.117, the version Debian 13 ships |

## Summary

- The ROM tries **eMMC first, then SD**. WAGO's first-stage loader on the eMMC then prefers the SD card.
  In practice an SD card wins, but only while the loader on the eMMC is intact.
- **The bootloader already on the device should boot a Debian SD card unmodified** (from source; not yet
  tested on hardware). It looks for a boot entry file on the card's second partition.
- No secure boot and no signature checks were found in the boot path.
- RAUC can be removed without changing the bootloader.
- Debian's stock kernel cannot run this board. A custom non-RT kernel is needed.
- KBUS: the kernel driver is open source, but the library that talks to the I/O modules is not.

## Which SDK version matches

There is **no FW31 tag and no FW31 image** in either WAGO repository. The tags go from FW30 to FW32.
FW30 is the closest:

| Item | Device (FW31) | FW30 | FW32 |
|---|---|---|---|
| barebox | 2021.10.0-w04.03.04_15 | same version | w04.05.01_15 |
| Kernel | 6.6.94-rt56-**w05.08.02** | 6.6.94-rt56-**w05.08.01** | 6.6.151-rt78 |
| 750-8212 device tree | `/boot/am335x-pfc-750_8212.dtb` | compiles to the same content | not compared |

The device tree comparison ignored phandle numbers and `__symbols__`. The source for the
`w05.08.01` to `w05.08.02` kernel change is not published, so what changed is unknown.

## Boot chain

### 1. ROM

`CONTROL_STATUS` (0x44E10040) reads `0x0080031C` (`docs/device/10-bootloader-state.txt`):

| Field | Value | Meaning |
|---|---|---|
| SYSBOOT[4:0] | `11100b` | MMC1, MMC0, UART0, USB0 (TI SPRUH73Q, Table 26-7) |
| SYSBOOT[15:14] | `10b` | 25 MHz crystal; dmesg shows the same clock |
| devtype, bits 10:8 | `011b` | General Purpose device, so no secure boot |

MMC1 is the eMMC and MMC0 is the SD slot. The ROM can load from raw offsets or from a FAT partition.
The raw offsets 0x0, 0x20000, 0x40000 and 0x60000 hold no loader (only the partition table is in the
first 1 MiB), so it loads the file `mlo` from the active FAT partition, `mmcblk1p1`.

### 2. MLO (first stage)

`bb:arch/arm/mach-omap/xload-pfc.c`, `pfc_xload()`:

1. If a card is inserted and SD boot is not disabled, load `barebox.bin.pfc200v3` from the card's first
   FAT partition, then try the legacy name `barebox.img`.
2. Otherwise try raw eMMC slots, then `barebox.bin.pfc200v3` from `mmcblk1p1`.

If the card has no barebox file, the eMMC copy is used and boot continues normally.

### Resolving the SD versus internal question

- WAGO's README (`sdk:README.md`, section 7) says SD is checked before internal memory. That is true of
  the **MLO**, not of the ROM.
- The upstream document named in the brief, `Documentation/boards/am335x/wago-pfc.rst`, **does not
  exist**: not in v2026.12.0, nor in the v2021.10.0, v2023.01.0, v2024.01.0 or v2025.01.0 tags. Upstream
  has only the G1 board, `arch/arm/boards/wago-pfc-am35xx`. G2 support exists only in WAGO's fork.

**Consequence:** if `mlo` on the eMMC is damaged but still looks valid, the ROM will run it and never
reach the SD card. `mmcblk1p1` is the one partition that must not be touched.

### 3. barebox

Scripts are in `bb:defaultenv/defaultenv-pfc-base/`. `bin/pfc-config-default-boot` builds the boot order:

| Order | Source | Boot entry file |
|---|---|---|
| 1 | SD, second partition | `/boot/sd/loader/entries/PFC-750-821x-000c.conf` |
| 2 | eMMC, slot 1 (`mmcblk1p7`) | `/boot/emmc0/loader/entries/PFC-750-821x-000c.conf` |
| 3 | eMMC, slot 2 (`mmcblk1p10`) | `/boot/emmc1/loader/entries/PFC-750-821x-000c.conf` |

- `000c` is the DEVCONF value stored in the EEPROM at 0x1FE. The device returns `0c 00`.
- The entry file names the kernel, DTB, optional initrd and kernel options. Paths are relative to the
  entry's own directory (`bb:common/blspec.c`, `blspec_scan_file()`).
- The DTB's `compatible` must include `wago,am335x-pfc-750_821x-000c`, or the entry is ignored.
- The root device is whatever `root=` says in the entry. Stock uses `/dev/mmcblk1p7` for slot 1.
- barebox reads the MAC address from the EEPROM and writes it into the DTB, so Linux gets the original MAC.

**Files on the SD card's FAT partition that change boot behaviour**, and must not be there by accident:
`custom_setup.sh`, `downgrade.bin.pfc200v3`, `uImage`, `barebox.env`.

### 4. Kernel handover: two traps

- **Watchdog.** barebox arms it at 20 s, then passes `omap_wdt.early_enable omap_wdt.timer_margin=30`.
  Something in Linux must take over within about 30 s or the board resets. The driver must be built in,
  and systemd must service `/dev/watchdog`.
- **Silent console.** The EEPROM boot-mode byte is `00`, so barebox prints nothing and passes
  `console=null`. Our entry file can add `console=` for Linux without touching the EEPROM. Seeing
  barebox's own output would need an EEPROM change.

## Storage layout (eMMC)

From `docs/device/05-storage.txt`. MBR partition table, 512-byte sectors.

| Partition | Start | Size | Label | Use |
|---|---|---|---|---|
| raw | 0 | 4 MiB | | Partition table; the rest is unused or old factory data |
| p1 | 8192 | 16 MiB | `boot` | FAT, active: `mlo`, `barebox.bin.pfc200v3` |
| p2 | 40960 | | | Extended partition |
| p5 | 49152 | 7 MiB | `log_backup` | Logs |
| p6 | 65536 | 7 MiB | `settings` | Settings |
| p7 | 81920 | 303 MiB | `rootfs.1` | Slot 1, **currently running** |
| p8 | 704512 | 1535 MiB | `home1` | /home |
| p9 | 3850240 | 1535 MiB | `home2` | Second home |
| p10 | 6995968 | 303 MiB | `rootfs.2` | Slot 2, **marked bad** |
| p11 | 7618560 | 8 MiB | | All zeros |

The eMMC hardware boot partition `boot0` is all zeros. `boot1` was not read.

EEPROM (I2C 0x54, 64 KiB, map in `bb:arch/arm/dts/eepromparts.dtsi`): boot mode, DEVCONF, two MAC
addresses, an encryption key at 0x2080 and the boot state at 0x2100. The encryption key and MAC regions
were deliberately not read.

## RAUC and the bootloader

RAUC itself is only a Linux program. The A/B logic belongs to barebox's *bootchooser*, which keeps a
priority and an attempt counter per slot in the EEPROM (`bb:arch/arm/dts/bootchooser.dtsi`).

| State on this device | Attempts | Priority |
|---|---|---|
| rootfs.1 | 3 | 20 |
| rootfs.2 | 0 | 0 (disabled) |

- Every eMMC boot uses one attempt (`bb:common/bootchooser.c`, `bootchooser_get_target()`).
- Stock Linux restores them with `rauc status mark-good`
  (`sdk:ptxproj/projectroot/etc/init.d/finalize_root`).

**What breaks without RAUC:**

- *Booting from SD:* nothing. The bootchooser is not involved.
- *Booting from eMMC, slot 2 disabled (as now):* the counter runs down on warm reboots, reaches zero, and
  barebox resets it (`reset_attempts="all-zero power-on"`). Boot continues.
- *Booting from eMMC, slot 2 enabled:* after three warm reboots barebox would switch to slot 2. So slot 2
  must stay disabled, or a small service must reset the counter.
- *Bootloader updates:* stock delivers them in RAUC bundles. Without RAUC there are none.
- *Fallback:* there is no second system. Recovery is by SD card.

## Signatures and secure boot

- The SoC is a General Purpose part (`devtype` above).
- `bb:arch/arm/configs/am335x_pfc_defconfig` does not enable forced signed images or FIT signatures.
  barebox's default check is a checksum only (`BOOTM_VERIFY_HASH` in `bb:common/bootm.c`).
- RAUC bundles are signed, but that only governs WAGO's updater.

## Kernel options

| | A. Debian's `linux-image-armmp` | B. WAGO's changes on plain 6.6 | C. 6.12 + small patch set |
|---|---|---|---|
| Boots this board | **No** | Yes, expected | Yes, expected |
| Updates | Debian | WAGO, irregular | We rebuild from Debian's source |
| Patching | n/a | About 170,000 added lines, mostly other products | Few files |

**Why A fails** (`docs/device/11-debian-armmp-config-check.txt`): the drivers for the PMIC (`TPS65218`),
Ethernet switch (`KSZ8863_SMI`, `MDIO_GPIO`), RTC (`RS5C372`), external watchdog and NVRAM are off. The
PMIC feeds the eMMC and SD supplies in the device tree, so storage would not come up either. It also has
no device tree for this model.

**WAGO's own tree has the RT patch already merged**, so turning RT off in its config would still leave RT
patches in the source. Option B therefore means WAGO's changes re-applied to an unpatched kernel.

What option C needs, tested with a dry-run patch against 6.12.117:

| Hardware | In mainline 6.12 | WAGO change | Result on 6.12 |
|---|---|---|---|
| Device tree | Base only | `am335x-pfc-750_8212.dts` and 8 included files | Must be added |
| Ethernet (CPSW + KSZ8863) | Yes | Turns off the switch's internal 1.8 V regulator; LED mode | Needs porting |
| | | CPSW VLAN handling | Applies |
| PMIC | Yes | Allows load switches | Applies |
| RTC | Yes | Crystal trim; without it the clock drifts | Applies |
| SoC watchdog | Yes | Start-up fix | Applies |
| External watchdog | Yes | Enable pin | Needs porting |
| RUN/STOP switch | Yes | Worker thread | Applies; probably not needed |
| LEDs, SD, eMMC, I2C, EEPROM | Yes | None required | |
| RS-232/485 | UART yes | `omap-serial-rtu.c`: mode select on GPIO3_19 | Small replacement needed |
| NVRAM (128 KiB) | Yes, via UIO | GPMC change | Applies |
| KBUS | No | `spi-kbus.c`, `wsysinit.c`, SPI changes | SPI part needs porting |

The switch's 1.8 V setting describes how the board is powered. It should be kept, not dropped.

"Applies" means the patch fits. Nothing has been compiled or run yet.

**USB:** every USB node is disabled in `k66:am335x-pfc.dtsi` and Linux lists no USB devices. This model
has no usable USB port.

**Serial ports:** `ttyO0` is the service port, `ttyO1` is RS-232/485, `ttyO5` is the KBUS controller.

## KBUS without WAGO's RT kernel and proprietary code

| Layer | Open? | Without RT and WAGO code |
|---|---|---|
| Kernel driver `k66:drivers/spi/spi-kbus.c` | Yes, GPL | Has no build dependency on RT. It raises the priority of the DMA interrupt thread, which exists only with RT or `threadirqs`; if missing it logs a message and continues |
| Protocol library `libpackbus` | **No** | Binary only. Its build rule points to WAGO's internal source directory |
| Device layer `libdal` | **No** | Binary only |

This was the state before the project had its own KBUS code. **It has been solved since:** the driver was ported (kernel patch 9) and
`kbus.py` replaces the two libraries. Only the co-processor's program still comes from WAGO. See [KBUS.md](KBUS.md).
