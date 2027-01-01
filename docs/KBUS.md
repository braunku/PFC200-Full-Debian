# KBUS programming guide

How to read and write the I/O modules (WAGO 750/753 series) from your own program on this Debian system. It is written
for developers and for coding assistants such as Claude Code: it needs no other document. Give the assistant this file and say what
the program should do.

## Rules
Follow these in every program that uses the bus directly.

1. **One program at a time.** `/dev/kbus0` belongs to `pfc200-iod`. Stop it first, or use its socket (level 2).
   Take an exclusive `flock` on the device; `kbus.py` does this for you.
2. **Keep exchanging.** Outputs are valid only while frames keep coming. Exchange a frame about every 10 ms, also when nothing changes.
3. **Switch the outputs off yourself** at the end: clear, then exchange once more, in a `finally` block and on SIGTERM.
   What modules do when a program crashes has not been tested. Do not rely on it.
4. **Do not send command `0xa3`** and do not load the kernel module with `allow_fw_update=1`. They can replace the program of the
   bus co-processor. The driver refuses both by default.
5. **Do not guess the layout.** Digital modules report only their size, and frame positions depend on all modules. Use
   `kbus_map.layout()`.
6. **Writing switches real things.** Ask what is wired to the outputs before running a program that writes.
   This is not a safety function.

## Which level to use
| Level | Use it when | Keeps web page and all protocols |
|---|---|---|
| 1. [MQTT](MQTT.md), [OPC UA](OPCUA.md), [EtherNet/IP](ETHERNETIP.md) or [Modbus](WEB.md#modbus-server) | the program is on another machine, or 100 ms is fast enough | yes |
| 2. Socket of `pfc200-iod` | a local program; a new value reaches the outputs within about 10 ms, once a second within 70 ms | yes |
| 3. Python module `kbus` | the program must control the bus cycle itself | no |
| 4. `ioctl` on `/dev/kbus0` | the same in C or another language | no |

Levels 2 to 4 need root.

```
modules ── KBUS ── co-processor (XE164) ── SPI ── spi-wago-kbus (kernel) ── /dev/kbus0
                                                                               │
                                   kbus.py + kbus_map.py ── pfc200-iod ── /run/pfc200-iod.sock ── web page, MQTT, OPC UA, data layer
                                                                  └── Modbus TCP and RTU, EtherNet/IP
```

| File | Content |
|---|---|
| `/usr/lib/python3/dist-packages/kbus.py` | device access, process image |
| `/usr/lib/python3/dist-packages/kbus_map.py` | frame layout for all module types |
| `/usr/lib/python3/dist-packages/pfc200panel.py` | RUN/STOP switch and LEDs |
| `/usr/lib/python3/dist-packages/eip.py` | EtherNet/IP adapter and scanner |
| `/usr/sbin/pfc200-iod` | I/O service: cycle, socket, Modbus |
| `/usr/sbin/pfc200-kbus-load` | loads the co-processor's program |
| `kernel/patches/0009-…KBUS….patch` | kernel driver |

In the repository the first six are under `packages/pfc200-kbus/`.

## The process image
All levels number inputs and outputs the same way, like a WAGO fieldbus coupler. There is one image for inputs and one for
outputs. In each:

1. first the **words** (16 bits) of the analog and special modules, in the order of the modules,
2. then, from the next word on, the **bits** of the digital modules, in the order of the modules.

Example: 8DI, 8DO, 4AI, 4DO, 2AO.

| Image | Words | Digital bits |
|---|---|---|
| Inputs | word 0-3: 4AI | bit 0-7: 8DI, in word 4 |
| Outputs | word 0-1: 2AO | bit 0-7: 8DO, bit 8-11: 4DO, in word 2 |

- **Digital channel numbers start at 0 and count digital channels only.** Channel 1 of the first digital output module is 0.
- Analog values are raw numbers. A 0-10 V output takes 0 to 32767 for 0 to 10 V. Other modules differ: see the module's manual or
  `pfc200web/catalog.py`.
- Some digital modules add diagnostic bits to the input image.

## Level 2: the socket of pfc200-iod
Unix stream socket `/run/pfc200-iod.sock`, root only. Send one JSON object per line; each gets one line back. An error is
`{"error": "<text>"}`.

| Request | Effect |
|---|---|
| `{"op": "status"}` | modules, process image, state of the bus, the servers and the front panel |
| `{"op": "manual", "id": "<your id>", "start": true}` | take over the outputs. Locks out all protocols. Refused while STOP holds the outputs back |
| `{"op": "manual", "id": "<your id>"}` | keep them. At least every 15 s, otherwise all outputs go off. A write counts too |
| `{"op": "write", "id": "<your id>", "bit": 0, "value": 1}` | digital output, by digital channel number |
| `{"op": "write", "id": "<your id>", "word": 0, "value": 16384}` | word of the output image, 0 to 65535 |
| `{"op": "manual_end", "id": "<your id>"}` | all outputs off, give the outputs back |
| `{"op": "rescan"}` | look for modules again; outputs go off for a moment |
| `{"op": "panel"}` | RUN/STOP switch and USR LEDs. Needs no manual mode |
| `{"op": "panel", "run": true, "leds": {"u1": "green"}}` | set them, both parts optional, only in remote mode: see [PANEL.md](PANEL.md) |

This is the "manual mode" of the web page: only one user at a time, and a second `start` with another id is refused.
`config`, `source_write` and a `status` request with `lease` are for the web page, MQTT, OPC UA and the data layer. Do not use them in other programs.

Important fields of the `status` answer:

| Field | Meaning |
|---|---|
| `running`, `error` | is the bus running, and if not, why |
| `writer` | who may write: `manual`, `modbus`, `eip`, `opcua`, `data` (the [data layer](DATALAYER.md)) or `mqtt` |
| `panel` | `switch` and `leds`. `outputs` in `panel.switch.blocked` means: STOP, all outputs are held off |
| `modules[]` | `id` (see [module identification](#module-identification)), `bits`, `kind`, and `in` and `out` as `[first bit in the image, number of bits]` |
| `image.in`, `image.out` | process images as hex. Words are little-endian |
| `image.in_first`, `image.out_first` | first digital bit of the image; the digital channel number is counted from here |

```python
# example: socket
import json, socket, time

class Io:
    def __init__(self, name):
        s = socket.socket(socket.AF_UNIX); s.connect('/run/pfc200-iod.sock')
        self.f, self.id = s.makefile('rw'), name
    def __call__(self, op, **q):
        self.f.write(json.dumps({'op': op, 'id': self.id, **q}) + '\n'); self.f.flush()
        r = json.loads(self.f.readline())
        if 'error' in r and op != 'status': raise RuntimeError(r['error'])
        return r

def digital_input(status, channel):
    image = status['image']; bit = image['in_first'] + channel
    return bytes.fromhex(image['in'])[bit >> 3] >> (bit & 7) & 1

io = Io('my-program')
io('manual', start=True)
try:
    for value in (1, 0, 1):
        io('write', bit=0, value=value)
        time.sleep(0.5)
    print('outputs', io('status')['image']['out'])
finally:
    io('manual_end')
```

## Level 3: the Python module kbus
Stop the service, run your program, start the service again:

    sudo systemctl stop pfc200-iod
    sudo python3 my_program.py
    sudo systemctl start pfc200-iod

```python
# example: python
import signal, sys, time
import kbus

signal.signal(signal.SIGTERM, lambda *a: sys.exit())    # so that "finally" runs
bus = kbus.KBus()                                       # raises kbus.Busy if another program has the bus
for i, m in enumerate(bus.modules, 1):
    print(f'module {i}: id {kbus.module_id(m):#06x}, {m["bits"]} bits')

period, due, end = 0.01, time.monotonic(), time.monotonic() + 3
check = 0
try:
    while time.monotonic() < end:
        bus.set_bit(0, int(time.monotonic() * 2) % 2)   # your logic: blink digital output 1
        bus.exchange()                                  # send outputs, receive inputs
        inputs = bus.input_image()                      # bytearray: words first, then digital bits
        if time.monotonic() >= check:                   # is the bus healthy? takes 59 ms, so not in every cycle
            if any(bus.status()[5:]): raise kbus.KBusError('bus error')
            check = time.monotonic() + 5
        due = max(due + period, time.monotonic())
        time.sleep(due - time.monotonic() if due > time.monotonic() else 0)
finally:
    bus.clear(); bus.exchange(); bus.close()
```

| Member | Meaning |
|---|---|
| `KBus(dev='/dev/kbus0')` | opens and locks the device, switches the ready interrupt on, reads the modules and calculates the layout |
| `modules` | list of dictionaries, see [module table](#module-table) |
| `exchange()` | one bus cycle: sends the output frame, returns the raw input frame |
| `set_bit(channel, value)` | digital output, by digital channel number from 0. Sent with the next `exchange()` |
| `set_word(index, value)` | word of the output image, 0 to 65535 |
| `clear()` | all outputs 0. Also only sent with the next `exchange()` |
| `input_image()` | input image of the last `exchange()` as `bytearray` |
| `outputs` | output image as `bytearray`; read only, change it with `set_bit` and `set_word` |
| `in_bits`, `in_first`, `out_bits`, `out_first` | size of the images in bits, and their first digital bit |
| `in_spans`, `out_spans` | `(first bit, number of bits)` for each module |
| `status()` | nine words, see [commands](#commands) |
| `hold(seconds, period=0.01)` | exchanges for some time. Handy for tests |
| `close()` | releases the bus. Does not switch outputs off |

Reading values out of the input image:
```python
def digital_in(bus, image, channel):
    bit = bus.in_first + channel
    return image[bit >> 3] >> (bit & 7) & 1

def word_in(image, index):              # signed: int.from_bytes(..., 'little', signed=True)
    return image[2 * index] | image[2 * index + 1] << 8
```

Errors: `kbus.Busy` (another program has the bus), `kbus.KBusError` (the co-processor refused a command), `OSError` (see
[errors](#errors)), `kbus_map.Unsupported` (a module whose layout is not known, for example with a mailbox). `Busy` and
`KBusError` are kinds of `OSError`.

A `KBus` object is not thread-safe. Use one thread for the bus and a lock around the image.

### Run it as a service
```ini
# /etc/systemd/system/my-io.service
[Unit]
Description=My I/O program
Requires=pfc200-kbus.service
After=pfc200-kbus.service
Conflicts=pfc200-iod.service

[Service]
ExecStart=/usr/bin/python3 /opt/my-io/main.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
```
`sudo systemctl disable --now pfc200-iod && sudo systemctl enable --now my-io`. The I/O page, the front panel, Modbus, EtherNet/IP and the modules in
MQTT, OPC UA and the data layer do not work meanwhile. `pfc200-kbus.service` loads the co-processor and must stay enabled.

## Level 4: /dev/kbus0
Character device, root only. Everything is little-endian. Frames and commands are limited to 4096 bytes. A call blocks until the
transfer is finished.

| Call | Effect |
|---|---|
| `flock(fd, LOCK_EX \| LOCK_NB)` | not enforced by the driver, but `kbus.py` and `pfc200-iod` rely on it. Always do it |
| `write(fd, &one, 4)` | switches the ready interrupt on. **Required once after opening**, otherwise every transfer times out. Returns 0, which is not an error |
| `ioctl(fd, 0x40184b01, &data)` | process data: sends and receives a frame of the same length |
| `ioctl(fd, 0x401c4b02, &cmd)` | command and answer |
| `ioctl(fd, 0x40084b03, …)` | SPI settings. Not needed: the driver sets the right ones |
| `ioctl(fd, 0x40184b04, …)` | raw transfer. Refused with `EPERM` |

```c
struct kbus_data { uint8_t *tx, *rx; uint32_t len;            uint8_t *err, *err_state; uint32_t timeout_ms; };
struct kbus_cmd  { uint8_t *tx, *rx; uint32_t tx_len, rx_len; uint8_t *err, *err_state; uint32_t timeout_ms; };
```
`err` must point to a byte. It becomes 1 if the co-processor signals an error. `err_state` is not used by this driver. A
`timeout_ms` of 0 means 10 ms. The return value is the number of bytes sent and received, or -1.

### Commands
A command is made of 16-bit words: `code, 0` without an argument, `code, 1, argument` with one. The answer has three words
of header, then the data. The low byte of the second header word is an error code, 0 for success. Ask for `6 + 2 × data words` bytes.

| Code | Argument | Data words |
|---|---|---|
| `0xb0` status | none | 9: number of modules; frame length in bytes; offset of the output data in bits; multiplex cycles; unknown; four error words, all 0 when healthy |
| `0xc1` | none | position of each module in the frame, in bits |
| `0xc2` | none | size of each module in bits |
| `0xc3` | none | kind of each module |
| `0xc4` | register number | this register of each module |

`0xc1` to `0xc4` return one word for each module. Read the status first and do not ask with 0 modules.

### Module table
`kbus.py` collects this in `modules`:

| Key | Meaning |
|---|---|
| `pos` | position in the frame in bits, without the output offset |
| `bits` | size in the frame |
| `kind` | bit 7 set: analog or special ("complex") module. Bit 0: has inputs, bit 1: has outputs |
| `r10` | register 10: width in the frame |
| `r11` | register 11: number of channels in bits 8-12 |
| `r12` | register 12: size of a channel, inputs in the low byte, outputs in the high byte; bit 15: has a status byte |
| `r13` | register 13: data type in the low byte, flags in the high byte |
| `r33` | register 33: size of a mailbox |
| `r30`, `r8` | registers 30 and 8: article number, see below |

### Module identification
`kbus.module_id(m)` returns the word a coupler would report:
- Digital: `0x8000 | bits << 8 | (kind & 3)`. A 750-530 with 8 outputs is `0x8802`. The article number cannot be read.
- Others: the number after "750-", so `550` for a 750-550. It is register 30 divided by 10, or for older modules a table for register 8.

### Frame layout
Sent and received frames have the same length (status word 1). The co-processor uses 16-bit words, so **the two bytes of
each word are swapped**: byte `n` of the bit stream is at `n ^ 1` in the buffer.

**Digital modules:** channel `k` of a module (from 0):

    p    = pos + k                    for inputs
    p    = pos + output offset + k    for outputs    (offset = status word 2)
    byte = (p >> 3) ^ 1
    mask = 0x80 >> (p & 7)

**Analog and special modules:** some have status bytes between the data bytes, and some take several frames for all their data (multiplex
cycles). The rules are in `_complex()` in `kbus_map.py`. Use that code instead of writing it again:

```python
import kbus_map
bits, first, table, spans = kbus_map.layout(modules, out=True, out_offset=status[2])
# table: {bit of the image: (multiplex cycle, byte in the frame, mask)}
```
With more than one multiplex cycle, `kbus.py` sends all cycles as one buffer of `frame length × cycles` bytes. Digital outputs are
repeated in every cycle.

### Example in C
Switches digital output 1 on for two seconds. Works with digital modules only.

```c
/* example: c */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

struct kbus_data { uint8_t *tx, *rx; uint32_t len;            uint8_t *err, *err_state; uint32_t timeout_ms; };
struct kbus_cmd  { uint8_t *tx, *rx; uint32_t tx_len, rx_len; uint8_t *err, *err_state; uint32_t timeout_ms; };
#define KBUS_DATA _IOW('K', 1, struct kbus_data)
#define KBUS_CMD  _IOW('K', 2, struct kbus_cmd)

static int fd;

/* answer must have room for 3 + words */
static int command(uint16_t code, uint16_t *answer, int words)
{
	uint16_t tx[2] = { code, 0 };
	uint8_t err = 0, state = 0;
	struct kbus_cmd c = { (uint8_t *)tx, (uint8_t *)answer, sizeof(tx), 6 + 2 * words, &err, &state, 5000 };

	if (ioctl(fd, KBUS_CMD, &c) < 0) { perror("command"); return -1; }
	return answer[1] & 0xff ? -1 : 0;
}

static int exchange(uint8_t *tx, uint8_t *rx, uint32_t len)
{
	uint8_t err = 0, state = 0;
	struct kbus_data d = { tx, rx, len, &err, &state, 1500 };

	if (ioctl(fd, KBUS_DATA, &d) < 0) { perror("exchange"); return -1; }
	return 0;
}

int main(void)
{
	static uint8_t tx[4096], rx[4096];
	uint16_t st[3 + 9], pos[3 + 255], kind[3 + 255];
	const struct timespec period = { 0, 10 * 1000 * 1000 };
	uint32_t on = 1;
	int i, n, len, first = -1;

	fd = open("/dev/kbus0", O_RDWR | O_CLOEXEC);
	if (fd < 0) { perror("/dev/kbus0"); return 1; }
	if (flock(fd, LOCK_EX | LOCK_NB)) { fprintf(stderr, "bus in use: systemctl stop pfc200-iod\n"); return 1; }
	if (write(fd, &on, sizeof(on)) < 0) { perror("interrupt"); return 1; }

	if (command(0xb0, st, 9)) return 1;
	n = st[3]; len = st[4];
	if (!n || n > 255 || !len || len > 4096 || command(0xc1, pos, n) || command(0xc3, kind, n)) return 1;
	for (i = 0; i < n && first < 0; i++)
		if (!(kind[3 + i] & 0x80) && kind[3 + i] & 2) first = pos[3 + i] + st[5];
	if (first < 0) { fprintf(stderr, "no digital output module\n"); return 1; }
	printf("%d module(s), %d bytes, output 1 is bit %d of the frame\n", n, len, first);

	tx[(first >> 3) ^ 1] |= 0x80 >> (first & 7);
	for (i = 0; i < 200 && !exchange(tx, rx, len); i++) nanosleep(&period, NULL);
	memset(tx, 0, sizeof(tx));
	return exchange(tx, rx, len) ? 1 : 0;
}
```

    gcc -Wall -O2 -o kbus-demo kbus-demo.c
    sudo systemctl stop pfc200-iod; sudo ./kbus-demo; sudo systemctl start pfc200-iod

## Errors
| Error | Meaning |
|---|---|
| `ENOENT` for `/dev/kbus0` | the kernel driver is not loaded: `lsmod \| grep kbus` |
| `EBUSY`, `ETIMEDOUT` | the co-processor does not answer. Is its program loaded (`systemctl status pfc200-kbus`)? Is the interrupt switched on? |
| `ENODATA` | the co-processor reports an error. Read the status words 5 to 8 |
| `EPROTO` | damaged answer to a command. Send it again |
| `EPERM` | firmware update or raw transfer, which are blocked |
| error word not 0, or status words 0-3 changed | a module was removed or lost its supply. Close, open and read the modules again. `pfc200-iod` does this by itself |

**Start the co-processor again:** `sudo /usr/sbin/pfc200-kbus-load`. It resets the bus, so stop every program that uses it first.

The co-processor loses its program at every reset or loss of power. The program is WAGO's and not part of this project; the
[install guide](INSTALL.md#8-turn-on-the-io-modules) says how to copy it from your controller to `/var/lib/pfc200-kbus/`.

## Timing
Measured on the 750-8212 with one 750-530:

| | Time |
|---|---|
| `exchange()` | 0.3 ms, longest 2.8 ms |
| commands `0xc1` to `0xc4` | 0.4 ms |
| **command `0xb0`, `status()`** | **always about 59 ms. No frame can be exchanged meanwhile** |
| 10 ms cycle in Python for one minute, without `status()` | 99 % of the gaps up to 12 ms, longest 19 ms |

So call `status()` only as often as you need it to notice a fault. `pfc200-iod` does it once a second, which means one gap of
about 60 ms every second for its clients too. If that is too long for your program, use level 3 and check less often.

This is a standard kernel without real-time extensions: under load, single gaps can be longer than measured here. Do not build logic that
needs an exact cycle time. More modules make the frame and the cycle longer.

## Develop without hardware
`pfc200-iod --simulate FILE` offers the same socket with simulated modules. `test/data/modules.json` is an example of the file. It runs on a PC:

    export PYTHONPATH=packages/pfc200-kbus/usr/lib/python3/dist-packages
    export PFC200_IOD_SOCKET=/tmp/iod.sock PFC200_IOD_CONFIG=/tmp/io.json
    python3 packages/pfc200-kbus/usr/sbin/pfc200-iod --simulate test/data/modules.json

`test/io-service.py` tests the service this way.

## What was tested
- The three complete examples in this file (socket, Python, C) ran on a 750-8212 with one 750-530.
- The layout of all module types was compared with WAGO's own library on made-up module combinations, not on real modules.
- **Not tested on hardware:** input, analog and special modules, several modules, multiplex cycles, and what outputs do when a program crashes.
