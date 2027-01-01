# EtherNet/IP

The controller can be a remote I/O rack for a PLC that speaks EtherNet/IP, such as an Allen-Bradley Logix controller. The page
**EtherNet/IP** switches this adapter on and has a test scanner to try it, or any other adapter, without a PLC.

- The adapter is **not certified by ODVA** and uses no registered vendor number.
- It **has not been tested with a real PLC**; see [what was tested](#what-was-tested).
- EtherNet/IP has no password. While the adapter is on, everybody in the network can set the outputs.

## Quick test
1. Switch the adapter on.
2. In the part *Test scanner*, leave the address `127.0.0.1` (this controller) and press **Auto configure**. The scanner asks the adapter
   for its assembly instances and sizes and fills in all settings.
3. Press **Connect**. Inputs appear, and the output buttons switch real outputs.

## Assembly instances
A PLC and an adapter exchange two blocks of data, again and again: outputs from the PLC to the adapter (O → T) and inputs back (T → O).
Which data is in a block is chosen by a number, the *assembly instance*. Choose one for each direction. The page shows what each one
contains, with the byte positions for the modules in your node:

![Assembly instances](images/web-eip-assemblies.png)

| Output instance | Contains | | Input instance | Contains |
|---|---|---|---|---|
| **101** | analog and digital outputs | | **104** | status, analog and digital inputs |
| **102** | digital outputs only | | **105** | status, digital inputs |
| **103** | analog outputs only | | **106** | status, analog inputs |
| **198** | nothing, read only | | **107** | analog and digital inputs |
| **199** | nothing, listen only | | **108** | digital inputs only |
| | | | **109** | analog inputs only |

Which pair to take:

| Modules in the node | Output | Input |
|---|---|---|
| digital and analog, or if in doubt | 101 | 104 |
| only DI and DO | 102 | 105 |
| only AI and AO | 103 | 106 |
| the PLC must only read | 198 | 104 to 109 |

- Within a block come first the analog words (two bytes, low byte first), then the digital bits, each in the order of the modules. Special
  modules count as analog. Digital channel 1 is bit 0 of the first digital byte.
- **Status byte:** 0 means all right, 1 means that the module bus is not running.
- Without modules of a kind, its part has 0 bytes.
- Adding or removing a module changes the sizes. The PLC must then be set up again.

The numbers 101 to 109 are those in WAGO's manual of the 750-341 coupler. 198, 199, the configuration instance 100 and the
meaning of the status byte are choices of this project and may differ from a WAGO coupler.

## Set up a Logix controller
Add a *Generic Ethernet Module*. These are the usual fields; the steps were not tried on a real Logix controller.

| Field | Value |
|---|---|
| Comm Format | Data - SINT |
| IP address | address of the controller |
| Input | instance 104, size from the page |
| Output | instance 101, size from the page |
| Configuration | instance 100, size 0 |
| RPI | 10 ms or more; 5 ms is the lowest |

For a read-only module choose *Input Data - SINT* and output instance 198.

## All settings of a scanner
The controller is the **adapter** (target). Your PLC or program must be the **scanner** (originator). Two adapters cannot talk to each other: a
program that offers both, such as ROVE or Cairn, needs the device type *EtherNet/IP Scanner*. The page shows this table with the sizes for your modules.

| Setting | Value | Notes |
|---|---|---|
| Output instance (O → T) | 101 to 103 | from the PLC to the controller; size from the page |
| Input instance (T → O) | 104 to 109 | from the controller to the PLC; size from the page |
| Config instance | 100, size 0 | |
| Input only instance | 198 | heartbeat, size 0 |
| Listen only instance | 199 | heartbeat, size 0; needs another connection with multicast |
| RPI | 10 ms or more | 5 ms is the lowest |
| O → T header | run/idle (`run_idle`) | 32 bits |
| T → O header | none (`modeless`) | |
| Connection type | point to point, both directions | T → O can be multicast |
| Transport | class 1, cyclic | |
| Timeout multiplier | 4 or more | 16 if the connection drops out |
| Vendor ID, device type, product code | 65535, 12, 8212 | electronic key; 0 = do not check |
| Revision | 1.1 | |
| Ports | TCP 44818, UDP 2222 | |

Sizes are in bytes without header and sequence count.

Byte and bit numbers count from 0. With input instance 104 or 105 byte 0 is the status byte. In a node with digital modules only, DI 1 is therefore input byte 1
bit 0, and DO 1 is output byte 0 bit 0. In ROVE addresses: `in:1.0` and `out:0.0`.

## Behaviour
- **One PLC controls the outputs.** A second one is refused, but up to 16 connections can read.
- **PLC in program mode:** all outputs go off.
- **Connection lost:** all outputs go off, or keep their state if you tick that box.
- **RUN/STOP switch at STOP**, if set to hold the outputs back: the connection stays open, outputs stay off.
- EtherNet/IP sets the outputs only if it is [allowed to](WEB.md#who-sets-the-outputs).
- MS is green while the adapter is on. NS is green with a connection, flashes green without one, and flashes red after a lost one.

| Port | Use |
|---|---|
| TCP and UDP 44818 | sessions, messages, search for devices |
| UDP 2222 | the cyclic data |

Besides cyclic data the adapter answers read and write messages to the assemblies (class 4, attribute 3; attribute 4 is the size), the identity
object (class 1) and the network objects (0xF5, 0xF6).

## Devices that run all the time
The page can also keep connections to other adapters open, with named variables. [DATALAYER.md](DATALAYER.md#devices) describes this.

## Test scanner
![Scanner](images/web-eip-scanner.png)

- **Find devices** lists everything in the network that answers.
- **Auto configure** works for adapters with the numbers of a WAGO coupler and for the OpENer sample application. For other
  devices enter the numbers and sizes from their manual or EDS file.
- *Modules*, *with status byte* and *read only* choose which instances it takes.
- *Run/idle header*: on for nearly all devices with outputs. *Heartbeat only*: for the instances 198 and 199.
- *Run* switches between run and program mode of the simulated PLC.
- Connecting to a device takes over its outputs. If a PLC already controls it, the device refuses.

## Timing
Scanner on a PC, adapter on the 750-8212 with one 750-530, 10 ms, 15 seconds each: 1500 packets, none lost. The time between two packets
was 10 ms in the middle, 99 % were below 19 ms, the longest was 33 ms. This is not a real-time system.

## What was tested
- The cyclic exchange, by unicast and multicast, on a real 750-530 and with simulated modules of all kinds, **only with this project's own scanner**.
  A mistake that is the same in both would not be noticed.
- Search, identity, reading and writing by message with the independent library pycomm3.
- The form of the connection request was compared with the source code of the open projects OpENer and EEIP.
- **Not tested:** a real PLC, input and analog modules on a real bus, and the scanner with devices of other makers.
