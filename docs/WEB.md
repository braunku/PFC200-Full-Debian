# Web pages

Open `http://<address of the controller>`. The first visit asks for a setup code and a new password; the
[install guide](INSTALL.md#7-open-the-web-page) says where to find the code. If you forget the password, set a new one
over SSH or the service port: `sudo pfc200-web --set-password`.

**HTTP is not encrypted.** Anyone who can listen in on the network can read the password and what you type in the shell. Switch on
HTTPS under Setup, or use the pages only in a network you trust. Whoever has the password controls the whole controller.

| Page | What it does |
|---|---|
| Status | Picture of the controller with all protocols and devices, health checks, open ports, and processor, memory and storage use over the last 10 minutes, hour or day |
| I/O modules | Picture of the node with live LEDs, a card for every module with all its values, manual mode |
| Front panel | RUN/STOP switch and USR LEDs, and who controls them: see [PANEL.md](PANEL.md) |
| Modbus server | Makes the controller answer like a WAGO coupler, by TCP, RTU or both. Off until you switch it on |
| Data layer | Global variables with live values, and mappings between them, the modules and other devices: see [DATALAYER.md](DATALAYER.md) |
| Modbus client | Devices that are read and written all the time, and a test client for single requests that shows the raw frames |
| MQTT | Publishes the modules and the state of the controller, and accepts writes: see [MQTT.md](MQTT.md) |
| MQTT broker | Mosquitto on the controller: start, users, encryption, and a test client |
| EtherNet/IP | Adapter for a PLC, a scanner for other adapters that runs all the time, and a test scanner: see [ETHERNETIP.md](ETHERNETIP.md) |
| OPC UA | Server with or without encryption, users, certificates: see [OPCUA.md](OPCUA.md) |
| Logs | System log with search and live view, delete entries, send the log to a syslog server |
| Storage | How full the SD card and the internal flash are, what uses the space, the boot device, upload and download of files, copy to the internal flash |
| Shell | A terminal in the browser, logged in as the normal user |
| Setup | Names, logo, time, network, RS-232/485, password, HTTPS, restart |

The history of the graphs is kept in memory and starts again after a restart.

A changed network setting is a trial for two minutes. If you do not confirm it, the controller goes back to the old
one, so a wrong address cannot lock you out.

## Status
![Status page](images/web-status.png)

![Connections](images/web-overview.png)

*Connections* shows every protocol on the left and every device of the [data layer](DATALAYER.md) on the right. A green line works, a dotted
line waits for somebody to connect, a red line is a fault with its reason beside it. Boxes without a line are off. Click a box to open its page.

Click a USR LED to switch it, or let all of them blink to find this controller among others.

## I/O modules
![I/O modules page in manual mode](images/web-io.png)

The picture shows the controller and all modules in their order, with live LEDs. Click a module to jump to its card; the slider
changes the size. Each module has a card in the colour of its type:

| Colour | Type | The card shows |
|---|---|---|
| Yellow | digital input | state of each channel |
| Red | digital output | state of each channel, buttons in manual mode |
| Green | analog input | raw value, real value, broken wire or short circuit if the module reports it |
| Blue | analog output | raw value, real value, slider and number field in manual mode |
| Orange | digital inputs and outputs | both |
| Grey | special modules | raw words |

Each card also gives the Modbus addresses of its channels. The bar above the picture says who sets the outputs at the moment.

The page works on a phone too, and has a light and a dark theme:

<img src="images/web-io-dark.png" alt="Dark theme" width="62%"> <img src="images/web-io-phone.png" alt="On a phone" width="24%">

### Who sets the outputs
Only one party at a time can write outputs. All others can read. With *Outputs may be set by* you choose:

| Choice | Effect |
|---|---|
| Automatic (default) | the first of these that is switched on: Modbus, EtherNet/IP, OPC UA, [data layer](DATALAYER.md#outputs-of-io-modules), MQTT |
| Modbus, EtherNet/IP, OPC UA, data layer or MQTT | only this one, even if others are on |

Manual mode comes before all of them. All outputs go off whenever this changes. At STOP nobody can write, if the
[switch is set up](PANEL.md#runstop-switch) that way.

### Manual mode
Manual mode switches real outputs. While it is on, Modbus (exception 6), EtherNet/IP, OPC UA, the data layer and MQTT cannot write. All outputs go off when
you end it, when you leave the page, or 15 seconds after the browser stops answering.

Digital modules report only their size, not their article number, so the page shows a likely one,
for example "750-530 or similar". You can change these labels under Setup.

## Modbus server
![Modbus server page](images/web-server.png)

Function codes 1, 2, 3, 4, 5, 6, 11, 15, 16, 22 and 23. TCP and RTU can run at the same time and work on
the same data. Modbus has no password: while a server is on, every device that reaches it can write the outputs.

Modbus RTU uses the serial port X3; the Modbus client cannot use it at the same time. RS-232 or RS-485 is chosen under Setup.

The process image is built like in a coupler: first the words of the analog and special modules, then the digital bits,
each in the order of the modules. Bit addresses count digital channels only.
**Inputs start at 0, outputs at 512 (`0x0200`)**, for registers and for bits.

| Address | Content |
|---|---|
| registers 0-255 (`0x0000`) | inputs |
| registers 512-767 (`0x0200`) | outputs, write and read back |
| `0x6000`-`0x62FB`, `0x7000`-`0x72FB` | the same from word 256 on |
| bits 0-511 (`0x0000`) | digital inputs |
| bits 512-1023 (`0x0200`) | digital outputs, write and read back |
| bits `0x8000`-`0x85F7`, `0x9000`-`0x95F7` | the same from bit 512 on |
| `0x1000`-`0x100B` | watchdog |
| `0x1020`-`0x1025` | error code and argument; size in bits of analog out, analog in, digital out, digital in |
| `0x1028`-`0x1031` | address source, statistics (9 words), connections, idle timeout (0.1 s), MAC address (3 words) |
| `0x2000`-`0x2023` | constants, firmware, series, article number, texts |
| `0x2030`-`0x2033` | module list; the first word is the controller, `8212` or a coupler number you choose |
| `0x2040` | write `0x55AA` or `0xAA55` to restart the I/O (Debian keeps running) |
| `0x3000`-`0x3016` | [front panel](PANEL.md#for-programs), an addition of this project |

**Register types.** What to choose in a Modbus client:

| Data | Type | First address (from 0) | Traditional number | Read | Write |
|---|---|---|---|---|---|
| outputs, as words | holding register | 512 | 400513 | FC 3, 23 | FC 6, 16, 22, 23 |
| outputs, single bits | coil | 512 | 000513 | FC 1 | FC 5, 15 |
| inputs, as words | input register | 0 | 300001 | FC 4 | - |
| inputs, single bits | discrete input | 0 | 100001 | FC 2 | - |

Some clients count from 1: enter 513 instead of 512 there, and 1 instead of 0. The address decides what you get, not the type:
FC 3 and FC 4 return the same data, and so do FC 1 and FC 2. A client that only knows holding registers can read the inputs from address 0.

FC 23 writes first and then reads, so the answer already contains the new outputs. It always writes at least one register;
to read without writing, use FC 3.

Addresses in the input and output areas that no module uses read as 0, so a client can read a whole block, for example 125 registers from 512.
Writing to an output that does not exist gives exception 2.

As on a WAGO coupler, a write to an address from 0 to 255 (bits: 0 to 511) also reaches the outputs, because inputs cannot be written.

**Watchdog:** write the time (0.1 s) to `0x1000`, the function codes that keep it alive to `0x1001` (bit 0 = FC 1), then a
non-zero value to `0x1003` to start it. When it runs out, all outputs go off and requests get exception 4 until a new
value is written to `0x1003`. `0xAAAA`, then `0x5555` in `0x1005` stops it.

### Differences from a real coupler
The map follows the manual of the 750-341. The manual of the 750-352/362 could not be checked.
- The manual pages we read do not say what a coupler's outputs do when the watchdog runs out. Here they go off.
- The order of the 9 statistics words and the default idle timeout of 60 s are from memory, not from the manual.
- The watchdog registers stay readable after the watchdog has run out.
- `0x100A`, `0x102B`, `0x1035`-`0x103B`, `0x1050` and `0x2035`-`0x2043` (except `0x2040`) have no function here.
- Modules with a mailbox, and data types this project does not know, stop the I/O with error 1/2 instead of giving wrong values.

### What was tested
- With hardware: one 750-530, by web page and Modbus.
- Without hardware: `test/io-service.py` checks the Modbus server, TCP and RTU, with simulated modules. The position of every process data
  bit was compared with WAGO's own library for several hundred made-up module combinations.
- **Not tested:** input, analog and special modules on a real bus, and Modbus RTU with a real device. Compare the first values you read with a meter.

## Modbus client
![Devices](images/web-devices.png)

Devices added here are read and written all the time, also when no browser is open. [DATALAYER.md](DATALAYER.md#devices) describes the settings.

![Test client](images/web-client.png)

The test client reads and writes registers and bits of any Modbus device, by TCP or on the serial port, and shows the raw frames. The serial part
is greyed out on a controller without a serial port, and refused while the Modbus RTU server uses the port.

## Data layer
![Data layer page](images/web-data.png)

Your own variables as a JSON object, shown with live values, and lines that copy values between them, the I/O modules and the devices.
[DATALAYER.md](DATALAYER.md) describes the page, the MQTT topics and what happens when something fails.

## MQTT
![MQTT page](images/web-mqtt.png)

Publishes every channel, the module list and the health of the controller as JSON, and accepts writes. [Sparkplug B](MQTT.md#sparkplug-b)
can be switched on beside it or instead. [MQTT.md](MQTT.md) describes the topics and messages.

## MQTT broker and test client
![MQTT broker page](images/web-broker.png)

Runs Mosquitto on the controller: start and stop, start with the controller, users, port 1883 and the encrypted port 8883. The test
client below it subscribes and publishes on any broker. Details are in [MQTT.md](MQTT.md#broker-on-the-controller).

## EtherNet/IP
![Assembly instances](images/web-eip-assemblies.png)

The controller as a remote I/O rack for a PLC. The page shows which data each assembly instance contains, and its scanner configures
itself with one click. [ETHERNETIP.md](ETHERNETIP.md) explains the instances and the settings for a PLC.

## OPC UA
![OPC UA page](images/web-opcua.png)

The same values and names as MQTT, for SCADA systems and other OPC UA clients. [OPCUA.md](OPCUA.md) describes the nodes and the security settings.

## Logs
![Logs page](images/web-logs.png)

**Clear** deletes every entry that the filter selects: search text, level, service and time together. With no filter it deletes
the whole log. The page first shows how many entries that is. The list shows at most 1000 entries, but Clear also deletes the
matching ones that are not in the list. *Download all* always gives the whole log.

journald itself can only delete whole files. The controller therefore writes the affected files again without the deleted entries,
and swaps a file only after the new one was checked. This takes about 6 ms per entry, half a minute for 5000 entries. Clear leaves one
new entry that says how many were deleted and from which address. Entries already sent to a syslog server stay there.

### Syslog server
| Setting | Choices |
|---|---|
| Send by | UDP (port 514), TCP (514), or TCP with TLS (6514) |
| Format | RFC 5424, or RFC 3164 for older servers |
| What is sent | everything, or only from a level on |
| Check the server with | TLS only: public certificate, your own certificate, or no check |

- Sending starts with the moment you switch it on. Older entries are not sent.
- While the server is away the controller remembers its place and sends the rest later. When a TCP connection breaks, the last few messages may
  be lost. After a power failure up to five minutes can arrive twice.
- UDP does not report whether messages arrive. Use *Send test message* and look at the server.
- UDP and TCP are not encrypted. Log entries can contain names and addresses.
- With TCP each message is one line; with TLS each has its length in front (RFC 5425). Line breaks inside a message become spaces.

Tested: UDP, TCP, TLS, lost connections and wrong certificates with `test/logs.py`, and TCP from the controller to a PC.
**Not tested:** any particular syslog product.

## Storage
![Storage page](images/web-storage.png)

The bar of the disk Debian runs from shows how full Debian is. For the other disk, *used* is everything that is not free, including partitions
that cannot be read. While Debian runs from the SD card, the internal flash is only read, never mounted.

### Files in the home directory
![Files](images/web-files.png)

- **Upload:** drop files anywhere on the page, or press *Choose files*. They go to the folder that is shown.
- **Download:** click a file. Click a folder to open it.
- Uploads continue while you look at another page here, but end when you close or reload the browser tab.
- The page asks before it replaces a file. An interrupted upload leaves the old file as it was.
- Folders cannot be uploaded or downloaded; pack them into a zip or tar file. Delete and rename files in the Shell.
- Everything happens with the rights of the normal user, and only inside the home directory. 50 MB always stay free on the card.
- Without HTTPS the files cross the network unencrypted.

Tested with `test/files.py` and in Chromium, with files up to 300 MB on a PC.

## Setup
![Setup page](images/web-setup.png)

## Copy to the internal flash
The controller can then start without an SD card. The page leads through three steps: download a backup of the internal
flash, prove with its checksum that the file is good, and type a confirmation. Then `pfc200-copy-to-flash`

1. erases partition 8 (`home1`, WAGO's data partition) and copies the running Debian to it,
2. compares the copy with the original,
3. adds the kernel to partition 7 and changes the boot entry there. WAGO's entry stays beside it as `PFC-750-821x-000c.wago`.

It never writes the bootloader partition, the partition table or the EEPROM. **So far this was tested only on a
disk image, not by starting a controller from it.** Have a [way back](RECOVERY.md) ready before you use it.

Afterwards shut down, take the card out and switch on. With a card inserted, the controller always starts from the card.
