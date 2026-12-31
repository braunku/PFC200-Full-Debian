# First boot on hardware

Everything here **needs hardware** and has not been tested. `test/check-image.sh` covers what can be checked without it.
Use only a 750-8212 G2 with nothing wired to it: no I/O, no fieldbus, no RS-485.

## 1. Backup
With the controller running its stock firmware and reachable over the network:

    ./backup.sh

It must end with `Backup complete and verified`. It only reads.

## 2. Recovery card
Stock FW30 from WAGO's GitHub release `FW30-V04.08.09`. FW31 is not published; the backup is the way back to it.

    build/recovery/PFC-G2-Linux_sd_V040809_30_rb45af5c7a3.img
    sha256 a338a6ade1b3aae9283341e07d4d884c8fa28eb71d1844a9ecc98ab96f1f58fd

Find the card with `lsblk -o NAME,SIZE,MODEL,TRAN` before and after inserting it. **Check the name twice: `dd` erases
whatever you name.** Replace `sdX`:

    sudo dd if=build/recovery/PFC-G2-Linux_sd_V040809_30_rb45af5c7a3.img of=/dev/sdX bs=4M conv=fsync status=progress

Test: power off, insert, power on. The serial port stays silent with stock firmware. Log in and run `cat /proc/cmdline`: it must contain
`root=/dev/mmcblk0p2`. Power off, remove the card, and check that the controller still starts normally without it.

## 3. Debian card
A second card, 4 GB or larger. Optional: edit `pfc200.conf` on its first partition for a fixed address.

    (cd out && sha256sum -c pfc200-750-8212-debian13.img.sha256)
    sudo dd if=out/pfc200-750-8212-debian13.img of=/dev/sdX bs=4M conv=fsync status=progress

Open the console first, then power on with the card inserted:

    python3 -m serial.tools.miniterm /dev/ttyUSB0 115200

The bootloader prints nothing on this controller (EEPROM boot mode `00`, see BOOT.md), so the first
seconds are silent. Then expected, in this order:

    Booting Linux on physical CPU 0x0
    Linux version 6.12.122-1-pfc200 (pfc200@build) ...
    ... Machine model: ... 750-8212 ...
    EXT4-fs (mmcblk0p2): mounted filesystem ...
    systemd[1]: ... Debian GNU/Linux 13 (trixie)
    ... Finished pfc200-firstboot.service - PFC200 first-boot setup.
    pfc200-xxxxxx login:

There is no console password: log in with `ssh -i ~/.ssh/pfc200 <user>@<address>`; the DHCP server shows the address.
Then:

    scp -i ~/.ssh/pfc200 test/on-device.sh <user>@<address>:
    ssh -i ~/.ssh/pfc200 <user>@<address> sudo ./on-device.sh

| What you see | Meaning |
|---|---|
| Stock firmware starts | barebox did not accept the entry (no message appears) |
| Nothing at all, or nothing after `Booting Linux` | kernel or console problem; note whether it restarts after about 30 s |
| Restarts after 20 to 40 s | the watchdog was not taken over in time |
| `Waiting for root device` | SD driver problem |

To go back at any time: power off, remove the card, power on. The internal storage was not changed.
