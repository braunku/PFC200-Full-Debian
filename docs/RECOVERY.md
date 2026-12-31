# Back to the WAGO firmware

**You only used the SD card:** power off, take the card out, power on. Nothing on the controller was changed.

**You copied Debian to the internal flash:** choose one of these.

## With WAGO's firmware on an SD card
This is the normal WAGO way and the safest, because it replaces everything. Prepare and test this card *before* you copy
Debian to the internal flash.
1. Write WAGO's SD card image for the 750-8212 (for example FW31) to a card.
2. Power off, insert the card, power on. The controller starts WAGO's firmware from the card.
3. Open WAGO's web page and copy the firmware from the card to the internal flash.
4. Power off, take the card out, power on.

## With your backup
This brings back exactly what was there, with all settings. Not tested yet.
1. Start the controller from the Debian SD card, so that the internal flash is not in use.
2. On your PC, check the backup's checksum again. Then run this from the folder with the backup. **It overwrites the whole
   internal flash of the controller**, and an interruption leaves it unable to start:

       ssh <user>@<address> 'sudo dd of=/dev/mmcblk1 bs=1M conv=fsync' < internal-flash.img

3. Compare before you restart. Both checksums must be the same:

       sha256sum internal-flash.img
       ssh <user>@<address> sudo sha256sum /dev/mmcblk1

4. Power off, take the card out, power on.

## Only the boot entry
Starts WAGO's system again without a backup. Its data partition `home1` stays erased, so programs and data
from there are gone. Not tested yet. Start from the Debian SD card, then:

    sudo mount /dev/mmcblk1p7 /mnt
    cd /mnt/boot/emmc0/loader/entries
    sudo cp PFC-750-821x-000c.wago PFC-750-821x-000c.conf
    cd / && sudo umount /mnt
    sudo mkfs.ext4 -L home1 /dev/mmcblk1p8

If the controller does not start at all, even with a card, the bootloader partition is damaged. This project never
writes to it. Contact WAGO support in that case.
