# Data layer

The controller talks to other devices all the time, keeps your own variables, and copies values between them, the I/O modules and MQTT.
It needs no program on the controller. The service is called `pfc200-data` and is off until you switch it on.

![Data layer page](images/web-data.png)

**It is not a safety function and not a PLC program.** It copies values and can invert a bit. For logic, use a program with
[MQTT](MQTT.md) or [the I/O socket](KBUS.md).

## First steps
1. **Modbus client** or **EtherNet/IP**: add a device and its variables.
2. **Data layer**: write your global variables as one JSON object and save.
3. In the mapping below, choose a variable on both sides. Press the arrow to turn the direction.
4. Switch the data layer on. **Status** shows a picture of the controller with a line to every device: green works, red is a fault.

## Devices
![Devices on the Modbus client page](images/web-devices.png)

| Kind | Page | Settings |
|---|---|---|
| Modbus TCP | Modbus client | address, port, unit, time between two scans (20 ms or more), timeout |
| Modbus RTU | Modbus client | unit, scan, timeout. All of them share the port X3 and its baud rate, parity and stop bits |
| EtherNet/IP | EtherNet/IP | address, assembly instances and their sizes, RPI. *Read from device* fills them in for a WAGO coupler or this controller |

- A device that does not answer is tried again after 1 second, then more slowly, at least every 10 seconds. The others continue.
- Every value is written again when a device comes back.
- Modbus RTU cannot be used while the Modbus RTU *server* has the port.
- An EtherNet/IP connection takes over the outputs of that device. If a PLC controls it, the device refuses.

### Variables

| Setting | Modbus | EtherNet/IP |
|---|---|---|
| Area | coil, discrete input, holding register, input register | input or output data |
| Address | register or bit, **counted from 0** | byte, counted from 0 |
| Type | `bool`, `int16`, `uint16`, `int32`, `uint32`, `float32`, `float64` | also `int8` and `uint8` |
| Bit | 0 to 15, for a `bool` in a register | 0 to 7 |
| Word order | high or low word first, for types with 32 or 64 bits | little-endian, as the protocol says |
| Access | read, read and write, or only write | inputs read, outputs read and write |
| Factor, offset, unit | value = raw value × factor + offset | the same |

Neighbouring registers are read with one request. Registers that no variable uses are never read. Normally a value is
written when it changes; *write in every scan* is for devices with a watchdog. To write one bit of a register, the controller reads
the register and writes it back, so another program must not change that register at the same moment.

## Global variables
One JSON object, nested as you like:

```json
{
  "tank": {"level": 0, "setpoint": 50, "pump": false},
  "line": {"name": "Line 1", "motors": [{"run": false, "amps": 0}]}
}
```

- The value you write is the **start value** and decides the kind: number, text, or true/false.
- After saving, the page shows the objects with their live values. Open an object to see what is in it; press a value to change it.
- Saving keeps the live value of every variable that is still there with the same kind. **A restart of the service or the controller
  begins with the start values again.**
- Names may not contain `/ + # $`, and `set` cannot be a name. `null` has no kind and is refused.
- A variable that a mapping writes cannot be changed by hand or by MQTT.

## Mapping
Either side can be a global variable, a channel of an I/O module or a variable of a device. So a module and a fieldbus
device can also be connected directly.

- Only one mapping can write to a destination, and circles are refused. The page says which mappings are in conflict.
- Chains work: A to B and B to C pass a value on in one cycle.
- A number becomes `true` when it is not 0. A value that does not fit is an error on that line and is not written.
- **If the source fails**, the destination goes to 0, `false` or empty text (*off / 0*, the default), or keeps its last value.
- The cycle (*Copy every*) is 200 ms and can be 50 ms to 10 s.

### Outputs of I/O modules
Only one program at a time writes module outputs. With *Automatic* on the page I/O modules, the first of these that is on: Modbus, EtherNet/IP,
OPC UA, data layer, MQTT. The data layer counts as on while the service runs and a mapping writes a module output. If another one
has the outputs, the mapping shows this as its fault; choose *Data layer* as the writer there to change it.

### What happens when something stops

| Event | Module outputs | EtherNet/IP devices | Modbus devices |
|---|---|---|---|
| The service stops or crashes | off, at the latest after 5 seconds | the connection ends; the device decides | **keep the last value** |
| The cable to a device breaks | mappings from it: off, or the last value | the device decides | **keep the last value** |
| Manual mode | what you set by hand | not affected | not affected |

If a Modbus device must go to a safe state without the controller, use the watchdog of that device and *write in every scan*.

The RUN/STOP switch can hold the data layer back: see [PANEL.md](PANEL.md).

## MQTT
Switch on *Publish by MQTT* at the top of the page. The broker, login and node name come from the page [MQTT](MQTT.md); the data layer
has its own connection, so the MQTT service itself may be off. `pfc200/plc1` stands for your prefix and node name.

| Topic | Content |
|---|---|
| `pfc200/plc1/data` | all global variables as one JSON object |
| `pfc200/plc1/data/tank/level` | one variable, as a JSON value |
| `pfc200/plc1/devices/Pump station` | `{"online":true,"state":"running","values":{"level":1.25}}` |
| `pfc200/plc1/data-status` | `{"online":true}`; `false` when the service or its connection has ended |
| `pfc200/plc1/data-reply` | the answer to every write: `{"topic":"data/tank/pump/set","ok":true}`, or `"ok":false` with `error` |

Everything except the reply is retained and sent when it changes, at most once per interval of the page MQTT.

To write, if *Other devices may write by MQTT* is on:

| Topic | Message |
|---|---|
| `pfc200/plc1/data/tank/level/set` | `5` |
| `pfc200/plc1/data/set` | `{"tank":{"level":5,"pump":true}}`; only the variables you name change |
| `pfc200/plc1/devices/Pump station/setpoint/set` | `50` |
| `pfc200/plc1/devices/Pump station/set` | `{"setpoint":50}` |

If one value in a message is wrong, none of them is written. Retained writes are ignored, so an old command cannot come back after a restart.

```
mosquitto_sub -h 192.168.1.17 -u USER -P PASSWORD -v -t 'pfc200/plc1/data/#' -t 'pfc200/plc1/devices/#'
mosquitto_pub -h 192.168.1.17 -u USER -P PASSWORD -t pfc200/plc1/data/tank/pump/set -m true
```

## Export and import
Both are JSON files. The device files contain IP addresses but no passwords.

| Button | `format` in the file | Content |
|---|---|---|
| *Export* on a device, or *Export all* | `pfc200-devices` | devices with their variables, to use on another controller |
| *Export* on the page Data layer | `pfc200-datalayer` | global variables, mappings, devices, serial settings, cycle |

The settings are in `/etc/pfc200/data.json`. After changing that file by hand: `sudo systemctl restart pfc200-data`.
If two people have the page open, the second one to save is asked to load the page again.

## Limits and load
32 devices, 500 variables for each, 2000 global variables, 1000 mappings.

Measured on a 750-8212 with simulated modules, three Modbus TCP devices with 24 variables each scanned every 500 ms, and 28 mappings:

| Cycle | Processor | Memory |
|---|---|---|
| 100 ms | 16 % | 17 MB |
| 200 ms | 11 % | 18 MB |
| 1000 ms | 6 % | 17 MB |

The I/O service comes on top of that.

## What was tested
- `test/datalayer.py`, on a PC and on the 750-8212 (there without the EtherNet/IP part): settings, Modbus TCP, Modbus RTU over a simulated serial line,
  mappings to simulated modules, MQTT, lost and returning devices, manual mode, crash of the service.
- EtherNet/IP only against this project's own adapter.
- The web page in Chromium, wide and at the width of a phone.
- **Not tested:** devices of any other maker, Modbus RTU over the real serial port, input and analog modules on a real bus,
  running for days.
