# Plan: Debian on the WAGO 750-8212

Status: Phase 2 done: Debian boots from SD on a real controller. Phase 3 (internal storage) not started. Evidence is in [BOOT.md](BOOT.md).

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
   come from us, through our own signed apt repository.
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

## Decisions

1. **Kernel updates:** through `apt upgrade`, so the kernel packages need a signed apt repository. Its address is a local setting (`APT_REPO_URL`).
2. **KBUS:** open kernel driver and open Python tools. The co-processor's program is WAGO's, so each user copies it from their own controller.
3. **Serial cable:** available. The first boot will be watched on the service port.
4. **Network:** DHCP on X1 and X2.
5. **Login:** SSH public key built in, no password. Dedicated key `~/.ssh/pfc200`, one user with passwordless sudo, no root login.
6. **Existing data:** nothing on the device needs keeping. The verified backup is still required, because
   it is the only route back to exact FW31 and holds the factory data.
