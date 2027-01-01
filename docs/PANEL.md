# Front panel: RUN/STOP switch and USR LEDs

The page **Front panel** shows the switch and the LEDs U1 to U7 live and sets how they work. The status page shows them too.

![Front panel page](images/web-panel.png)

## USR LEDs
| Mode | Who sets them |
|---|---|
| **Local** (default) | You, in the browser. A click goes from off to green, red, orange and back to off |
| **Remote** | Programs: MQTT, OPC UA, Modbus or the local socket |

**Find a controller:** with several controllers in a panel, press *Blink all, to find this controller* on its status page. All seven LEDs flash orange.

## RUN/STOP switch
The controller has a run state, RUN or STOP. The RUN LED shows it: green is RUN, red is STOP. The mode decides who changes it.

| Mode | RUN and STOP come from | What STOP can hold back |
|---|---|---|
| **Local** | the switch | the outputs, Modbus TCP, Modbus RTU, EtherNet/IP, OPC UA, the data layer, MQTT, the MQTT broker: tick what you want |
| **Remote** (default) | programs, or the buttons on the page | only the outputs |

- *Hold back the outputs* switches all outputs off at STOP. Nobody can write them until RUN, not even manual mode.
- A service that is held back stops at STOP and starts again at RUN. It also stays off if the controller starts at STOP.
- In remote mode only the outputs can be held back. Otherwise a STOP sent by MQTT would also cut off the way to send RUN.
- In remote mode the position of the switch does nothing by itself, but programs can read it, for example as a selector switch.
- As delivered, nothing is ticked, so the switch changes nothing until you set it up.
- In the position RESET the run state stays as it is. RESET and the RST button can be read by programs.

**This is not a safety function.** STOP is handled by software. Use an emergency stop circuit for anything that can hurt somebody.

## For programs
`<node>` stands for the beginning of all names, `pfc200/<host name>` unless you change it on the MQTT page.

| | MQTT topic | OPC UA node | Modbus register |
|---|---|---|---|
| Switch position | `<node>/panel/switch` | `ns=1;s=<node>/panel/switch/position` | `0x3000`: 0 unknown, 1 run, 2 stop, 3 reset |
| RUN or STOP | `<node>/panel/run`, write to `…/run/set` | `ns=1;s=<node>/panel/run` | `0x3001`: 1 run, 0 stop |
| Mode of the switch | in `<node>/panel` | `ns=1;s=<node>/panel/switch/mode` | `0x3002`: 0 local, 1 remote |
| RST button | in `<node>/panel` | `ns=1;s=<node>/panel/switch/rst` | `0x3003`: 1 pressed |
| Mode of the LEDs | in `<node>/panel` | `ns=1;s=<node>/panel/leds/mode` | `0x3004`: 0 local, 1 remote |
| LED U1 to U7 | `<node>/panel/leds/u1`, write to `…/u1/set` | `ns=1;s=<node>/panel/leds/u1` | `0x3010` to `0x3016` |

- RUN/STOP and the LEDs can be written only in remote mode. Otherwise the answer is an error, by Modbus exception 6.
- LED values are `off`, `green`, `red` and `orange`; `green-blink` and so on flash. By Modbus they are numbers: 0 off, 1 green, 2 red, 3 orange, plus 4 to flash.
- These registers are an addition of this project. A WAGO coupler does not have them.
- The front panel can be written whoever sets the outputs. Only the choice local or remote counts.

**Example: turn U2 green.** The LEDs must be in remote mode. The page *Front panel* shows these lines with your own names.

| With | Where | Send |
|---|---|---|
| MQTT | topic `pfc200/plc1/panel/leds/u2/set` | `green` |
| MQTT, several at once | topic `pfc200/plc1/panel/set` | `{"leds": {"u2": "green", "u3": "red-blink"}}` |
| Modbus | holding register 12305 (`0x3011`), function 6 | `1` |
| OPC UA | node `ns=1;s=pfc200/plc1/panel/leds/u2` | `"green"` (String) |

By MQTT:
```sh
mosquitto_pub -h 192.168.1.17 -u USER -P PASSWORD -t 'pfc200/plc1/panel/leds/u2/set' -m green
mosquitto_pub -h 192.168.1.17 -u USER -P PASSWORD -t 'pfc200/plc1/panel/leds/u1/set' -m red-blink
mosquitto_pub -h 192.168.1.17 -u USER -P PASSWORD -t 'pfc200/plc1/panel/set' -m '{"run": true, "leds": {"u1": "green", "u2": "off"}}'
```

In a program on the controller, as root:
```python
import json, socket

def panel(**change):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect("/run/pfc200-iod.sock"); f = s.makefile("rw")
        f.write(json.dumps({"op": "panel", **change}) + "\n"); f.flush()
        return json.loads(f.readline())

print(panel()["switch"]["position"])                    # run, stop, reset or unknown
panel(leds={"u1": "green", "u2": "red-blink"})          # LEDs in remote mode
panel(run=False)                                        # switch in remote mode
```
An answer with `error` says why something was refused.

The other LEDs belong to the system: SYS and I/O to the kernel and the module bus, RUN to the run state, MS and NS to [EtherNet/IP](ETHERNETIP.md).

## What was tested
- On a 750-8212: all seven LEDs in every colour and blinking, the switch at STOP; in local mode holding back the outputs and the OPC UA server.
- With a simulated switch: all positions, holding back every service, MQTT, OPC UA and Modbus.
- **Not tested on hardware:** turning the real switch while a service is held back, RESET, and the RST button.
