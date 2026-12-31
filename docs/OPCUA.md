# OPC UA

The controller can serve its I/O modules, its front panel and its health by OPC UA, with or without encryption. The names are those
of the [MQTT topics](MQTT.md#topics), so both use the same namespace.

![OPC UA page](images/web-opcua.png)

## Switch it on
1. Page **OPC UA**: add a user, or choose what clients without a login may do.
2. Switch the server on. The first start makes a certificate and takes about ten seconds.
3. Connect a client to `opc.tcp://<address>:4840`.
4. With encryption, the first attempt is refused. The client's certificate then appears under *Client certificates*. Compare the fingerprint, press
   **Trust**, and connect again. You can also add the certificate file of a client beforehand.

## Security
| Setting | Default | |
|---|---|---|
| Encrypted connections | on | Basic256Sha256, Aes128-Sha256-RsaOaep and Aes256-Sha256-RsaPss, each as *Sign* or *Sign and encrypt* |
| Connections without encryption | off | policy *None*. Passwords are still encrypted, the values are not |
| Clients without a login | not allowed | or read only, or read and write |
| Client certificates | only trusted ones | or every certificate; then only the password protects the server |
| Clients may set outputs, LEDs and RUN/STOP | on | off makes everything read only |

- Use *Sign and encrypt* if others can listen in. *Sign* protects against changes, not against reading.
- The old policies Basic128Rsa15 and Basic256 are left out because they use SHA-1.
- Users with a password may read and write. There are no finer rights.
- The certificate is self-signed and names the addresses the controller had when it was made. Make a new one after changing the address. After a change of the host
  name the controller makes one itself. Clients must trust the new one.
- Clients cannot add or delete nodes.

## Nodes
All values are in namespace 1. The node ID is a string: `ns=1;s=<base>/<node>/…`. Base and node name are set on the MQTT page. The examples use `pfc200/plc1`.

| Node ID after `ns=1;s=pfc200/plc1/` | Type | Write | Content |
|---|---|---|---|
| `status/online`, `status/io_running`, `status/writable` | Boolean | | module bus running; can outputs be written |
| `status/reason` | String | | if not, why |
| `modules/<module>/type`, `article`, `description`, `unit` | String | | about the module |
| `modules/<module>/id` | UInt16 | | identification of the module |
| `modules/<module>/inputs/<channel>` | Boolean, Double or UInt16 | | one input |
| `modules/<module>/outputs/<channel>` | Boolean, Double or UInt16 | yes | one output |
| `modules/<module>/raw_inputs/<channel>` | UInt16 | | raw word of an analog or special module |
| `modules/<module>/raw_outputs/<channel>` | UInt16 | yes | the same for outputs |
| `modules/<module>/faults/<channel>` | String | | broken wire or short circuit, if the module reports it |
| `panel/switch/position`, `panel/switch/mode` | String | | [front panel](PANEL.md) |
| `panel/switch/rst` | Boolean | | RST button |
| `panel/run` | Boolean | in remote mode | RUN or STOP |
| `panel/leds/u1` to `u7` | String | in remote mode | `off`, `green`, `red-blink`, … |
| `health/state`, `health/cpu_percent`, … | String, Double, Int64 | | as in the MQTT topic `health`, every 10 seconds |

- Digital channels are Boolean. Analog channels are Double in the unit of the module, or UInt16 if you choose raw numbers or the scaling is not known.
- Modules and channels are numbered from 1.
- Values are updated every 250 ms, adjustable from 50 ms. Subscriptions report changes; shorter pulses can be missed.
- When the module bus stops, `status/io_running` turns false and the modules keep their last values.

### Answers to a write
| Status code | Meaning |
|---|---|
| Good | the output is set |
| BadInvalidState | not possible now: read `status/reason` |
| BadOutOfRange | the value is not allowed, or the front panel is in local mode |
| BadTypeMismatch | wrong data type, for example an integer for a Boolean |
| BadUserAccessDenied | log in first |
| BadNotWritable | this node is read only |

## Who sets the outputs
Only one of Modbus, EtherNet/IP, OPC UA and MQTT at a time; all others can read. See [WEB.md](WEB.md#who-sets-the-outputs). When the OPC UA service stops, outputs it has set go off.
**A lost client does not switch outputs off:** if a program must keep an output alive, let it write regularly and add your own watchdog, or use Modbus or EtherNet/IP.

## Try it on a PC
Without encryption, after switching *Connections without encryption* on:
```sh
pip install asyncua
uals -u opc.tcp://192.168.1.17:4840 --user USER --password PASSWORD -n "ns=1;s=pfc200/plc1/modules" -d 3
uaread -u opc.tcp://192.168.1.17:4840 --user USER --password PASSWORD -n "ns=1;s=pfc200/plc1/modules/1/inputs/1"
uawrite -u opc.tcp://192.168.1.17:4840 --user USER --password PASSWORD -n "ns=1;s=pfc200/plc1/modules/3/outputs/1" -t bool true
```
Encrypted, with a certificate for the client:
```sh
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=my-pc" \
  -addext "subjectAltName=URI:urn:my-pc:client" -addext "extendedKeyUsage=clientAuth" \
  -addext "keyUsage=digitalSignature,nonRepudiation,keyEncipherment,dataEncipherment" \
  -keyout client.pem -outform DER -out client.der
uaread -u opc.tcp://192.168.1.17:4840 --user USER --password PASSWORD \
  --security Basic256Sha256,SignAndEncrypt,client.der,client.pem -n "ns=1;s=pfc200/plc1/status/online"
```
The first call is refused. Press *Trust* on the page and repeat it.

In Python:
```python
import asyncio
from asyncua import Client, ua

async def main():
    client = Client("opc.tcp://192.168.1.17:4840")
    client.set_user("USER"); client.set_password("PASSWORD")
    await client.set_security_string("Basic256Sha256,SignAndEncrypt,client.der,client.pem")
    async with client:
        output = client.get_node(ua.NodeId("pfc200/plc1/modules/3/outputs/1", 1))
        await output.write_value(True, ua.VariantType.Boolean)
        print(await output.read_value())

asyncio.run(main())
```

## How it is built
`pfc200-opcua-server` (C, with Debian's library open62541) speaks OPC UA. It runs as the user `nobody`, opens no files, and asks the service
`pfc200-opcua` (`pfc200web/opcua.py`) about every write, login and certificate. Both together use about 30 MB of memory. Settings are in `/etc/pfc200/opcua.json`, client certificates in `/etc/pfc200/opcua-clients/`.

## What was tested
- On a 750-8212 with one 750-530: encrypted login with certificate and password, reading and writing. A write was answered in 15 to 20 ms.
- `test/opcua.py` on a PC, with simulated modules of all kinds: every policy and mode, users, trust, refused writes, subscriptions. The client is the independent library asyncua.
- **Not tested:** other clients such as UaExpert or SCADA systems, and analog modules on a real bus.
