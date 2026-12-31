# Install Debian on a PFC200 from an SD card

For the **WAGO 750-8212, second generation (G2)** only. Other models have different boards; do not try it on them.

Debian runs entirely from the SD card. The internal storage, with the WAGO firmware, is not changed. To go back to
the WAGO firmware, power off, take the card out and power on.

**Before you start, disconnect everything the controller controls.** While Debian runs, there is no PLC program.

There are two ways:
- **[Quick way](#quick-way-directly-on-the-controller):** one command on the controller downloads a ready-made image and writes it to the card in the controller's slot.
- **[Build it yourself](#build-it-yourself):** for your own changes, or if the controller has no internet.

## Quick way: directly on the controller
You need a 750-8212 G2 that runs the WAGO firmware from its internal storage, with internet access, and an SD card of
4 GB or more in its slot. **Everything on the card will be erased.** No PC with Linux is needed, only a program for SSH.

1. Log in to the controller as `root` over SSH.
2. Run:

       wget -O /tmp/install.sh https://github.com/braunku/PFC200-Full-Debian/releases/latest/download/install.sh
       sh /tmp/install.sh

3. Type `ERASE` when it asks, then answer the questions: login name, password, SSH public key (optional) and the address of X1.
   Press Enter at the password for a random one.
4. Wait until it says `Done`. This takes about 10 minutes, depending on the card and the internet connection.
5. Write down the login and the **web page setup code** that it shows.
6. Type `RESTART`. The first start takes about two minutes.

Then log in with `ssh <login name>@<address>` or open `http://<address>`. If SSH warns that the host identification
changed, run `ssh-keygen -R <address>` on your PC.

What the script does:
- It refuses other models, a controller that already runs from an SD card, and cards that are too small.
- It writes only to the SD card and compares the whole card with the expected checksum afterwards.
- It writes the partition table last. If it is interrupted, the controller ignores the card and starts the WAGO firmware.
- It copies the three I/O bus files of the WAGO firmware (`/etc/specific/XE164L*.bin`) to the card, so I/O modules work without more steps.
- The image has no login and no password. Yours is created at the first start from what you typed; only an encrypted form of the password is on the card.

If you want to keep the settings and programs of the WAGO system safe, make a backup first (step 3 below).

If the controller has no internet, you can also write `pfc200-750-8212-debian13.img.xz` from the
[releases page](https://github.com/braunku/PFC200-Full-Debian/releases) with balenaEtcher (step 4 below). Then you **must** enter
`LOGIN_USER=` and `SSH_KEY=` in `pfc200.conf` on the card before the first start, or nobody can log in. The I/O bus
files have to be copied by hand (steps 3 and 8).

## Build it yourself
### What you need
- A 750-8212 G2 and a network with a DHCP server
- An SD card of 4 GB or more. Everything on it will be erased
- An x86-64 Linux PC with Docker, git and about 20 GB of free space, to build the image
- Optional: the WAGO service cable, to watch the start-up

Your SSH key goes into the image. It has no password, so nobody else can log in.

## 1. Make an SSH key

    ssh-keygen -t ed25519 -f ~/.ssh/pfc200

## 2. Build the image

    git clone https://github.com/braunku/PFC200-Full-Debian.git
    cd PFC200-Full-Debian
    ./build.sh
    test/check-image.sh

The build compiles a kernel, so it takes a while on a small PC. It uses 30 % of the processor; for more, run
`CPU_PERCENT=100 ./build.sh`. The login name is your own user name, or what you set in `PFC_LOGIN_USER`.

The check must not print `FAIL`:

![Output of test/check-image.sh](images/check-image.png)

The image is `out/pfc200-750-8212-debian13.img`.

## 3. Copy two things from the WAGO firmware
Do this while the controller still runs the WAGO firmware. `<address>` is the controller's IP address.

**The I/O bus files** (only if you want to use I/O modules). They belong to WAGO, so they are not in this project:

    mkdir -p kbus-files
    for i in 1 2 3; do ssh root@<address> "cat /etc/specific/XE164L$i.bin" > kbus-files/XE164L$i.bin; done

**A backup of the internal storage** (recommended). Copy `.env.example` to `.env`, fill in the address and login, then
run `./backup.sh`. It only reads, and must end with `Backup complete and verified`. Keep the backup private: it
contains the controller's keys.

## 4. Write the SD card
**On Windows, macOS or Linux with a program:** use [balenaEtcher](https://etcher.balena.io/). Choose the `.img` file,
choose the card, and start.

**On Linux in a terminal:** run this before and after inserting the card, to see which name is new:

    lsblk -o NAME,SIZE,MODEL,TRAN

Check the name twice, because `dd` erases whatever you name. Replace `sdX`:

    sudo dd if=out/pfc200-750-8212-debian13.img of=/dev/sdX bs=4M conv=fsync status=progress

**Fixed IP address:** the ports use DHCP. For a fixed address, open the card's small first partition (`PFC200`) and
edit `pfc200.conf` before the first start. Add no other files there; the bootloader could act on them.

## 5. Start the controller
1. Power off the controller.
2. Insert the card and connect a network cable to X1 or X2.
3. Power on. The first start takes about two minutes, because it creates keys and enlarges the file system.

The card's light blinks during the start. If it never lights up, try another card.

With the service cable (115200 baud, 8N1) you can watch. The first seconds are silent, because the bootloader
prints nothing:

![Serial console during start-up](images/boot.png)

The console shows a login prompt, but without a password you can only log in over the network.

## 6. Log in
Look up the address in your router; the name starts with `pfc200-`. X1 and X2 each have their own address.

    ssh -i ~/.ssh/pfc200 <user>@<address>

If SSH warns that the host identification changed, it still remembers the WAGO firmware at this address. Remove the
old entry with `ssh-keygen -R <address>`.

![First commands after logging in](images/system.png)

It is a normal Debian: use `sudo apt update` and `sudo apt install`.

To test the hardware:

    scp -i ~/.ssh/pfc200 test/on-device.sh <user>@<address>:
    ssh -i ~/.ssh/pfc200 <user>@<address> sudo bash on-device.sh

A port without a cable is reported as `FAIL`.

## 7. Open the web page
Open `http://<address>` in a browser. On the first visit you choose a password and enter a setup code. The code is
shown at the login prompt of the service port, or over SSH with `sudo pfc200-web --setup-code`. You can also choose the
code yourself before the first start: `WEB_SETUP_CODE=` in `pfc200.conf` on the card.

![Status page](images/web-status.png)

What the pages do is described in [WEB.md](WEB.md).

## 8. Turn on the I/O modules
Copy the files from step 3 to the controller:

    scp -i ~/.ssh/pfc200 kbus-files/XE164L?.bin <user>@<address>:
    ssh -i ~/.ssh/pfc200 <user>@<address>
    sudo install -m 600 XE164L?.bin /var/lib/pfc200-kbus/
    sudo systemctl start pfc200-iod

From now on the bus starts with the controller, and the web page shows the modules:

![I/O modules page in manual mode](images/web-io.png)

To use the bus from your own Python program, stop the service first, because only one program can use the bus:

    sudo systemctl stop pfc200-iod

`sudo kbus-walk` then **switches every digital output on**, one after another. From Python, as root:

```python
import kbus
b = kbus.KBus()
b.set_bit(0, 1)         # digital outputs 1 and 3 on
b.set_bit(2, 1)
b.hold(5)               # keep the bus running for 5 seconds
b.clear()
b.hold(0.5)             # all off
```

The [KBUS programming guide](KBUS.md) describes all ways to use the modules from your own program.

Only a 750-530 has been tested. What outputs do when a program stops or crashes has **not** been tested, so do not
control real equipment with this.

## Kernel updates
`apt upgrade` updates everything from Debian. The kernel and the `pfc200-*` packages come from this project, so you
build and serve them yourself:

1. Put `APT_REPO_URL=http://<your PC>:8150` in a file named `local.env` before you build the image.
2. After a new build, serve the folder `build/work/repo` at that address with any web server.

Back up the folder `keys/`. It holds the key that signs your packages.

## If something goes wrong

| What you see | What to do |
|---|---|
| The WAGO firmware starts | The card was not used. Reseat it, write it again, or try another card |
| Nothing on the network | Check the cable and your router's list; watch the start with the service cable |
| It restarts after 20 to 40 seconds | The watchdog reset it. Save the serial output and open an issue |
| The web page asks for a setup code | See step 7 |
| `pfc200-kbus` is "inactive", "condition failed" | The three files from step 3 are not in `/var/lib/pfc200-kbus/` |

To go back at any time, power off, remove the card and power on.
