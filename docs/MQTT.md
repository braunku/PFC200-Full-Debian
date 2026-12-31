# MQTT

The controller can publish its I/O modules and its own state to an MQTT broker, and other devices can set outputs. The
broker can be any MQTT broker, or Mosquitto on the controller itself.

## Switch it on
With the broker on the controller:
1. Page **MQTT broker**: add a user for each device, press *Start*, and switch on *Start with the controller*.
2. Page **MQTT**: press *Use the broker on this controller*. This makes the user `pfc200-io` with a random password.

With another broker, enter its address, user and password on the page **MQTT** and switch MQTT on.

![MQTT page](images/web-mqtt.png)

## Topics
All topics start with `<base>/<node>/`. The base is `pfc200` and the node is the host name; both can be changed. The
examples use `pfc200/plc1`. A module's number is its position in the node, starting with 1. Channels start with 1 too.

| Topic | Direction | Content |
|---|---|---|
| `status` | from the controller | online or not, and whether outputs can be written |
| `health` | from the controller, every 30 s | state of the controller |
| `modules` | from the controller | list of the modules |
| `io` | from the controller | all channels of all modules |
| `modules/<module>` | from the controller | all channels of one module |
| `modules/<module>/inputs/<channel>` | from the controller | one value |
| `modules/<module>/outputs/<channel>` | from the controller | one value |
| `modules/<module>/outputs/<channel>/set` | to the controller | set one output |
| `modules/<module>/set` | to the controller | set outputs of one module |
| `io/set` | to the controller | set outputs of several modules |
| `panel` | from the controller | [front panel](PANEL.md): RUN/STOP switch and USR LEDs |
| `panel/run`, `panel/switch`, `panel/leds/<led>` | from the controller | one value each |
| `panel/run/set`, `panel/leds/<led>/set`, `panel/set` | to the controller | set RUN or STOP, and LEDs |
| `get` | to the controller | ask for `status`, `health`, `modules`, `io` or `panel` |
| `reply` | from the controller | answer to every message sent to the controller |

Everything from the controller except `reply` is retained: a new subscriber gets the last state at once. A topic is sent
only when its content changes, at most every 500 ms (adjustable). Shorter pulses can be missed.

The one-value topics can be switched off if the broker should get fewer messages.

## Values
- **Digital channels** are `true` or `false`.
- **Analog channels** are numbers, in the unit of the module (°C, mA, V). You can choose raw numbers instead.
- **Other modules** (counters, serial interfaces) are raw words from 0 to 65535.

## Read
### Module list: `pfc200/plc1/modules`
```json
{"node": "plc1", "modules": [
  {"module": 1, "type": "DI", "article": null, "description": "Digital input, 8 ch", "id": 34817, "data": "boolean", "unit": null, "inputs": 8, "outputs": 0},
  {"module": 2, "type": "AO", "article": "750-550", "description": "2AO 0-10 V", "id": 550, "data": "number", "unit": "V", "inputs": 0, "outputs": 2}
]}
```
`type` is `DI`, `DO`, `DIO`, `AI`, `AO`, `SPECIAL` or `UNKNOWN`. `article` is `null` for digital modules because they report only their size.

### One module: `pfc200/plc1/modules/2`
```json
{"module": 2, "type": "AO", "inputs": {}, "outputs": {"1": 5.0, "2": 0.0}, "unit": "V", "raw_inputs": {}, "raw_outputs": {"1": 16384, "2": 0}}
```
Digital modules have no `raw_…` parts. An analog input with a broken wire or short circuit adds `"faults": {"<channel>": "<text>"}`.

### Whole node: `pfc200/plc1/io`
```json
{"node": "plc1", "modules": {"1": {"module": 1, "type": "DI", "inputs": {"1": true, "2": false}, "outputs": {}}}}
```

### Is it alive: `pfc200/plc1/status`
```json
{"online": true, "io_running": true, "writable": false, "reason": "the Modbus server is on, MQTT can only read"}
```
If the controller loses power or its connection, the broker publishes `{"online": false}` for it (last will). **The other
topics then still show the last known values**, so check `online` before you trust them.

### Health: `pfc200/plc1/health`
```json
{"state": "good", "cpu_percent": 15.7, "memory_percent": 20.4, "storage_percent": 12.0, "load": 0.4, "uptime_s": 4008, "time": 1798695539,
 "model": "WAGO PFC200 750-8212", "system": "Debian GNU/Linux 13 (trixie)", "kernel": "6.12.122", "boot_device": "SD card",
 "network": {"X1": ["192.168.1.17/24"], "X2": null}, "checks": {"<name>": {"state": "good", "text": "…"}}}
```
`state` is the worst of all checks: `good`, `warning` or `critical`. The checks are the ones on the Status page. A network
port without a cable is `null`.

### Front panel: `pfc200/plc1/panel`
```json
{"switch": {"position": "stop", "mode": "remote", "run": true, "rst": false}, "leds": {"mode": "remote", "u1": "red-blink", "u2": "off", "u3": "off", "u4": "off", "u5": "off", "u6": "off", "u7": "off"}}
```
`position` is where the switch stands, `run` is the state that counts. [PANEL.md](PANEL.md) explains both.

## Write
| Topic | Message |
|---|---|
| `pfc200/plc1/modules/3/outputs/1/set` | `true` |
| `pfc200/plc1/modules/2/outputs/1/set` | `5.0` |
| `pfc200/plc1/modules/3/set` | `{"outputs": {"1": true, "2": false}, "id": "a1"}` |
| `pfc200/plc1/modules/2/set` | `{"raw_outputs": {"1": 16384}}` |
| `pfc200/plc1/io/set` | `{"modules": {"3": {"outputs": {"1": true}}, "2": {"outputs": {"1": 5.0}}}}` |
| `pfc200/plc1/panel/leds/u1/set` | `green`, `red-blink`, `off` |
| `pfc200/plc1/panel/run/set` | `true` or `false` |
| `pfc200/plc1/panel/set` | `{"run": true, "leds": {"u1": "green", "u2": "off"}}` |

A digital output also takes `1`, `0`, `ON` and `OFF`. Outputs that a message does not name keep their state. If one item
of a message is wrong, nothing of the message is written.

Each message is answered on `pfc200/plc1/reply`:
```json
{"topic": "modules/3/set", "id": "a1", "ok": true}
{"topic": "modules/2/outputs/1/set", "ok": false, "error": "99 is outside the range of this output"}
```
`id` is optional and can be anything; use it to match answers to messages.

**Do not set the retain flag on writes.** The broker would send the command again at every connection, so the controller
ignores retained writes.

`get` works the same way: send `modules` to `pfc200/plc1/get` and the answer has the list in `data`.

Your own global variables and other fieldbus devices have [their own topics](DATALAYER.md#mqtt) beside these.

## Who may write
1. **Manual mode** on the web page comes first. Nobody else can write meanwhile.
2. If Modbus, EtherNet/IP or OPC UA is on, or a mapping of the [data layer](DATALAYER.md) writes outputs, that one writes the outputs. MQTT is read only; writes are answered with an error.
3. Otherwise MQTT writes. This can be switched off on the MQTT page.

You can also [choose MQTT](WEB.md#who-sets-the-outputs) on the page *I/O modules*; then it writes even if the others are on. The front panel
is separate: it can be written whenever it is in remote mode.

If the connection to the broker is lost, outputs set by MQTT go off after 5 seconds. You can change the time or let the
outputs keep their state. They also go off when the MQTT service stops.

This is not a safety function. Use real safety hardware for anything that can hurt somebody.

## Sparkplug B
Sparkplug B is a standard on top of MQTT. Systems such as Ignition find the controller and its modules by themselves. Switch it on
on the page **MQTT**, beside the topics above or instead of them.

The controller is an *edge node*, every module is a *device*:

| Topic | Content |
|---|---|
| `spBv1.0/PFC200/NBIRTH/plc1`, `NDATA` | `status/…`, `panel/…`, `health/…` |
| `spBv1.0/PFC200/DBIRTH/plc1/module3`, `DDATA` | `type`, `article`, `description`, `inputs/<channel>`, `outputs/<channel>`, `raw_inputs/…`, `raw_outputs/…` |
| `spBv1.0/PFC200/DCMD/plc1/module3` | to the controller: `outputs/<channel>`, `raw_outputs/<channel>` |
| `spBv1.0/PFC200/NCMD/plc1` | to the controller: `Node Control/Rebirth`, `panel/run`, `panel/leds/<led>` |
| `spBv1.0/PFC200/NDEATH/plc1`, `DDEATH` | the controller or a module is gone |

- `PFC200` is the group and `plc1` the edge node. Both can be changed. The edge node is the node name if you leave it empty.
- Digital channels are Boolean, analog channels Double with the property `engUnit`, raw words UInt16.
- A birth message has all values, a data message only those that changed. The *shortest interval* applies here too.
- The same [rules for writing](#who-may-write) apply. If one metric of a command is wrong, nothing of it is written.
  Sparkplug has no answer to a command: a refused one is shown on the MQTT page and in the log.
- **Primary host:** with a host ID set, the controller sends only while that host reports `online` on `spBv1.0/STATE/<host ID>`.
  When the host goes offline, the controller sends NDEATH and connects again. Leave it empty if you are not sure.
- The Sparkplug connection is separate from the normal one, because each needs its own last will. Outputs go off only when both are lost.
- Not supported: aliases, templates, data sets, and storing values while the connection is lost.

## Try it
```sh
sudo apt install mosquitto-clients
mosquitto_sub -h 192.168.1.17 -u USER -P PASSWORD -v -t 'pfc200/#'
mosquitto_pub -h 192.168.1.17 -u USER -P PASSWORD -t 'pfc200/plc1/modules/3/outputs/1/set' -m true
```
Encrypted, with the certificate from the button *Download for clients*:
```sh
mosquitto_sub -h 192.168.1.17 -p 8883 --cafile plc1-mqtt.crt -u USER -P PASSWORD -v -t 'pfc200/#'
```
In Python (`pip install paho-mqtt`):
```python
import json
import paho.mqtt.client as mqtt

NODE = "pfc200/plc1"

def on_connect(client, userdata, flags, reason, properties):
    client.subscribe([(f"{NODE}/modules/1", 0), (f"{NODE}/reply", 0)])
    client.publish(f"{NODE}/modules/3/set", json.dumps({"outputs": {"1": True}, "id": 1}))

def on_message(client, userdata, message):
    print(message.topic, json.loads(message.payload))

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.username_pw_set("USER", "PASSWORD")
client.on_connect, client.on_message = on_connect, on_message
client.connect("192.168.1.17")
client.loop_forever()
```

## Broker on the controller
![MQTT broker page](images/web-broker.png)

- Mosquitto is installed but off until you start it.
- Port 1883 is not encrypted: passwords can be read on the network. Limit it to the controller itself and use port 8883 if others can listen in.
- Port 8883 uses a self-signed certificate made on the controller. Clients need a copy of it. It is valid for the names and
  addresses the controller had when it was made; make a new one after changing the address.
- Every user can read and write every topic, so every user can switch outputs.
- The page writes `/etc/mosquitto/conf.d/pfc200.conf`. Put your own settings into another file in that folder.

The **test client** at the bottom of the page connects from the controller to any broker, by port 1883 or encrypted by 8883,
and can subscribe and publish.

## What was tested
- With hardware: one 750-530 with the broker on the controller; writing, reading, and locking by Modbus.
- With simulated modules on the controller: `test/mqtt.py`, all module types, wrong messages, lost connection, restart, front panel.
- Sparkplug B with simulated modules: `test/sparkplug.py` on the PC, and births and data from the controller. The messages were read and written with Google's
  protobuf library and the official format definition. This was not the Eclipse compatibility test (TCK).
- **Not tested:** analog modules on a real bus, brokers other than Mosquitto, and Sparkplug B with Ignition or another real host.
