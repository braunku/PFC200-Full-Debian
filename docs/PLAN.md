# Plan: Debian on the WAGO 750-8212

Status: **waiting for approval.** No build system has been written. Evidence is in [BOOT.md](BOOT.md).

## Recommended design

| Area | Choice | Why |
|---|---|---|
| Bootloader | Keep the one on the device | It already boots an entry file from SD. Not touching it keeps SD recovery working |
| Debian | 13 (trixie), armhf, official repos | Current stable |
| Kernel | Debian's 6.12 source, own config, small patch set, no RT | Debian's binary kernel lacks the PMIC and Ethernet drivers |
| Kernel type | Boot-critical drivers built in, no initrd | Faster boot inside the watchdog limit; fewer parts |
| Init | systemd, servicing the watchdog | Board resets if nothing does so within about 30 s |
| Network | systemd-networkd, `ethX1` and `ethX2` separate, DHCP | Simple; matches how the stock firmware splits them |
| Updates | apt; no RAUC, no slots | As required |

## SD card layout

| Partition | Content |
|---|---|
| 1, FAT, 16 MiB | Empty apart from a readme. barebox expects root on the *second* partition |
| 2, ext4, rest of card | Debian, including kernel, DTB and `/boot/sd/loader/entries/PFC-750-821x-000c.conf` |

- The filesystem is created without newer ext4 features that this 2021 bootloader may not read.
- The entry adds `console=ttyO0,115200n8` so the service port shows Linux boot messages.

## Packages we build

1. `linux-image-*-pfc200`: kernel, modules and DTB.
2. `pfc200-boot`: a hook that writes the entry file when a kernel is installed. It keeps the previous kernel.
3. `pfc200-base`: first-boot setup, network, watchdog and LED configuration, RS-485 helper.

**First boot:** grow the root filesystem, create SSH host keys, set the hostname, apply IP settings. The
build stops if neither an SSH key nor a password is supplied.

## Risks

| Risk | Handling |
|---|---|
| Watchdog resets during boot | Built-in driver, systemd takes over early, time measured on the first boot |
| Ethernet does not work on 6.12 | Serial console is the fallback; WAGO's changes on plain 6.6 are the second option |
| No barebox output if boot fails | Card out, power cycle: stock firmware starts again |
| eMMC loader damaged | No script writes to `mmcblk1p1` or the EEPROM |
| ext4 not cleanly unmounted | barebox does not replay the journal, so the kernel hook syncs after writing |

## Changes to the brief

1. **Recovery image.** WAGO has not published an FW31 image. Use **both**:
   - WAGO's FW30 SD image, tested on a second card. It has the same barebox version as your device.
   - A full backup of your own eMMC and EEPROM. This is the only way back to exact FW31.
2. **Kernel updates.** `apt upgrade` will update everything from Debian **except the kernel**, which has to
   come from us. See question 1.
3. **USB** will be reported as "not present" on this model.
4. **Backup timing.** Copying the eMMC while stock firmware runs from it gives an inconsistent copy. The
   clean way is to boot from an SD card and read the eMMC while it is unmounted. The FW30 recovery card
   can do this before any custom image is booted.

## Phases after approval

**Phase 2**
1. Containerised `./build.sh`, pinned versions, checksums.
2. Kernel: port patches, compile, check the DTB against the live one.
3. Root filesystem, packages and image; checks under qemu-user.
4. `backup.sh`, the recovery card procedure and `test/on-device.sh`.
5. *You:* test the recovery card, then take and verify the backup.
6. *You:* first boot of the Debian card, with nothing wired to the controller.

**Phase 3** (after the SD card is proven)
- p7 is 303 MiB, too small for Debian with compilers, so the eMMC needs new partitions.
- Proposal: leave p1 alone, keep p7 in place as the boot partition where barebox looks for it, and combine
  p8 to p10 into one root partition of about 3.3 GiB. Slot 2 stays disabled.
- This erases `/home` on the eMMC. The exact table will be shown for approval first.

## Open questions

1. **Kernel updates: how should they arrive?** Recommended: a `.deb` you install by hand, kept as a build
   output. The alternative is a small signed apt repository that you host, so `apt upgrade` covers the
   kernel too.
2. **Do you need KBUS I/O modules?** Recommended: include only the open kernel driver, as a later step.
   Reading and writing modules would need WAGO's binaries, which conflicts with requirement 5.
3. **Do you have a serial cable for the service port?** Strongly recommended for the first boot.
   Without one, a failed boot gives no information.
4. **Network defaults:** DHCP on both ports, or a static address on one? Recommended: DHCP on both.
5. **Login:** which SSH public key should be built in, and what user name?
6. **What is on the device now that you want to keep?** `/home` holds about 184 KB. The backup covers it.
