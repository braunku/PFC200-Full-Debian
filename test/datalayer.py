#!/usr/bin/python3
"""Tests the data layer with two simulated controllers: A runs it, B is the remote device by Modbus TCP, RTU and EtherNet/IP.
Runs as root in a Debian container with mosquitto, python3-paho-mqtt, python3-aiohttp, iproute2:
  docker run --rm -v $PWD:/r:ro IMAGE python3 /r/test/datalayer.py
--no-eip leaves EtherNet/IP out. Needed on a controller whose own adapter is on: the test would connect to the real outputs."""
import json, os, pty, select, signal, socket, subprocess, sys, tempfile, threading, time, tty
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); K, W = f'{R}/packages/pfc200-kbus', f'{R}/packages/pfc200-web/usr/lib/python3/dist-packages'
sys.dont_write_bytecode = True; sys.path[:0] = [W, f'{K}/usr/lib/python3/dist-packages']; T = tempfile.mkdtemp(); os.environ['PFC200_ETC'] = f'{T}/etc'
from pfc200web import dataconf as dc
import paho.mqtt.client as paho
bad = 0; EIP = '--no-eip' not in sys.argv
def check(name, got, want=True):
    global bad; ok = got == want; bad += not ok; print('ok  ' if ok else 'FAIL', name, '' if ok else f'got {got!r}, want {want!r}', flush=True)
def refuses(name, part, fn):
    try: fn(); check(name, 'accepted', part)
    except ValueError as e: check(name, part in str(e) or str(e))
def until(name, fn, want=True, t=8):
    end = time.time() + t
    while time.time() < end:
        try: x = fn()
        except (KeyError, OSError, TypeError) as e: x = repr(e)
        if x == want: break
        time.sleep(0.05)
    check(name, x, want)

# ---------------------------------------------------------------- settings
mk = lambda **q: dc.check({'devices': [], 'maps': [], 'globals': '{}', **q}, dc.DEFAULTS)
refuses('JSON mistake with its place', 'line 2, column', lambda: mk(globals='{"a": 1,\n b}'))
refuses('the same name twice', 'twice', lambda: mk(globals='{"a": 1, "a": 2}')); refuses('null', 'no type', lambda: mk(globals='{"a": null}'))
refuses('NaN', 'not possible', lambda: mk(globals='{"a": NaN}')); refuses('slash in a name', 'cannot be a name', lambda: mk(globals='{"a/b": 1}')); refuses('a list as root', 'one object', lambda: mk(globals='[1]'))
o, f = dc.parse_globals('{"t": {"l": [1, 2.5], "on": false}, "s": "x"}'); check('flat names', f, {'t/l/0': 1, 't/l/1': 2.5, 't/on': False, 's': 'x'}); check('object with live values', dc.build(o, {**f, 't/l/1': 9}), {'t': {'l': [1, 9], 'on': False}, 's': 'x'})
M = lambda l, r, to='right', **q: {'left': l, 'right': r, 'to': to, **q}
refuses('two sources', 'both write', lambda: mk(maps=[M('data/a', 'io/1/raw_out/1'), M('io/1/out/1', 'data/b', 'left')])); refuses('circle', 'circle', lambda: mk(maps=[M('data/a', 'data/b'), M('data/b', 'data/c'), M('data/a', 'data/c', 'left')]))
check('chain in the right order', dc.ordered(mk(maps=[M('data/b', 'data/c'), M('data/a', 'data/b')])['maps']), [1, 0])
D = lambda **q: {'name': 'd', 'kind': 'modbus_tcp', 'host': 'h', 'variables': [], **q}
refuses('two devices with one name', 'two devices', lambda: mk(devices=[D(), D()])); refuses('no host', 'host name', lambda: mk(devices=[D(host='a b')])); refuses('behind the last register', 'address must be', lambda: mk(devices=[D(variables=[{'name': 'v', 'type': 'float32', 'address': 65535}])]))
refuses('EtherNet/IP behind the data', 'behind the end', lambda: mk(devices=[D(kind='eip', input_size=4, variables=[{'name': 'v', 'type': 'int32', 'address': 1}])]))
for t, x in (('int16', -5), ('uint32', 4000000000), ('float32', 1.5), ('float64', 3.25), ('int32', -70000)):
    for order in ('high', 'low'): v = {'type': t, 'order': order}; check(f'{t} {order}', dc.from_words(v, dc.to_words(v, x)), x)
check('float, high word first', dc.to_words({'type': 'float32', 'order': 'high'}, 1.0), [0x3f80, 0]); check('factor', dc.from_words({'type': 'int16', 'scale': 0.1, 'offset': -10}, [255]), 15.5); check('factor back', dc.to_words({'type': 'int16', 'scale': 0.1, 'offset': -10}, 15.5), [255])
refuses('too large', 'does not fit', lambda: dc.to_words({'type': 'int16'}, 40000))
v = lambda a, t='uint16', **q: {'area': 'holding', 'address': a, 'type': t, 'access': 'r', **q}
check('neighbours are read together, gaps are not', [(b['addr'], b['count']) for b in dc.blocks([v(2, 'float32'), v(0), v(1), v(1, 'bool'), v(9)])], [(0, 4), (9, 1)]); check('at most 125 registers', [b['count'] for b in dc.blocks([v(i) for i in range(130)])], [125, 5])

# ---------------------------------------------------------------- two controllers
os.makedirs(f'{T}/bin'); open(f'{T}/bin/systemctl', 'w').write('#!/bin/sh\n'); os.chmod(f'{T}/bin/systemctl', 0o755); procs = []
def start(args, **env):
    p = subprocess.Popen([sys.executable, *args], env={**os.environ, 'PATH': f'{T}/bin:/usr/sbin:/usr/bin:/bin', 'PYTHONPATH': f'{W}:{K}/usr/lib/python3/dist-packages', 'PYTHONDONTWRITEBYTECODE': '1', **env}); procs.append(p); return p
def pair():
    a, b = pty.openpty(); tty.setraw(a); tty.setraw(b); return a, b, os.ttyname(b)
(a1, b1, s1), (a2, b2, s2) = pair(), pair()         # serial cable between A and B
def cable():
    while True:
        for f in select.select([a1, a2], [], [])[0]: os.write(a2 if f == a1 else a1, os.read(f, 512))
threading.Thread(target=cable, daemon=True).start()
def iod(n, cfg, serial='/dev/null'):
    d = f'{T}/{n}'; os.makedirs(f'{d}/leds'); open(f'{d}/switch', 'w').write('run'); json.dump(cfg, open(f'{d}/io.json', 'w'))
    for l in ('run', 'ms', 'ns', *(f'u{i}' for i in range(1, 8))):
        for c in ('green', 'red'): os.makedirs(f'{d}/leds/pca955x:{l}-{c}')
    start([f'{K}/usr/sbin/pfc200-iod', '--simulate', f'{R}/test/data/modules.json'], PFC200_IOD_SOCKET=f'{d}/s', PFC200_IOD_CONFIG=f'{d}/io.json', PFC200_SERIAL=serial, PFC200_SWITCH=f'{d}/switch', PFC200_LEDS=f'{d}/leds', PFC200_PANEL_RUN=f'{d}/panel')
def ask(path, **q):
    with socket.socket(socket.AF_UNIX) as s: s.settimeout(15); s.connect(path); f = s.makefile('rw'); f.write(json.dumps(q) + '\n'); f.flush(); return json.loads(f.readline())
A = lambda **q: ask(f'{T}/A/s', **q); B = lambda **q: ask(f'{T}/B/s', **q)
iod('A', {'data': True}); iod('B', {'modbus': True, 'port': 15502, 'rtu': True, 'unit': 7, 'parity': 'N', 'eip': EIP}, s2)
os.makedirs(f'{T}/etc'); procs.append(subprocess.Popen(['mosquitto', '-p', '11883'], stderr=subprocess.DEVNULL))
json.dump({'host': '127.0.0.1', 'port': 11883, 'base': 't', 'node': 'n', 'interval_ms': 100}, open(f'{T}/etc/mqtt.json', 'w'))
def output(who, bit): i = who(op='status')['image']; b = bytes.fromhex(i['out']); at = i['out_first'] + bit; return b[at >> 3] >> (at & 7) & 1
def outword(who, w): b = bytes.fromhex(who(op='status')['image']['out']); return b[w * 2] | b[w * 2 + 1] << 8

GLOBALS = '{"tank": {"level": 0.0, "pump": false, "set point": 100}, "text": "x", "list": [1, 2], "raw": 0, "bit": false, "lamp": false}'
hr = lambda n, a, t='uint16', **q: {'name': n, 'area': 'holding', 'address': a, 'type': t, **q}
CFG = {'cycle_ms': 50, 'mqtt': True, 'serial': {'baud': 9600, 'parity': 'N', 'stop': 1}, 'globals': GLOBALS, 'devices': [
    {'name': 'tcp', 'kind': 'modbus_tcp', 'host': '127.0.0.1', 'port': 15502, 'scan_ms': 100, 'variables': [hr('ao1', 512, access='rw'), hr('ao2', 513, 'int16', access='rw', scale=0.1), hr('ai1', 0), {'name': 'do1', 'area': 'coil', 'address': 512, 'access': 'rw'}, hr('bit9', 514, 'bool', bit=9, access='rw'), hr('nothing', 5000), {'name': 'di1', 'area': 'discrete', 'address': 0}]},
    {'name': 'rtu', 'kind': 'modbus_rtu', 'unit': 7, 'scan_ms': 150, 'variables': [hr('constant', 0x2002), {'name': 'do3', 'area': 'coil', 'address': 514, 'access': 'rw'}]},
    {'name': 'gone', 'kind': 'modbus_tcp', 'host': '127.0.0.1', 'port': 1, 'variables': [hr('x', 0)]}, {'name': 'off', 'on': False, 'kind': 'modbus_tcp', 'host': '127.0.0.1', 'variables': [hr('x', 0)]}],
  'maps': [M('data/tank/set point', 'dev/tcp/ao1'), M('data/tank/level', 'dev/tcp/ai1', 'left'), M('data/tank/pump', 'io/3/out/1'), M('data/raw', 'io/1/in/1', 'left'), M('io/3/out/2', 'data/bit', 'left', invert=True), M('data/lamp', 'dev/tcp/do1'),
           M('io/3/out/3', 'dev/gone/x', 'left'), M('io/3/out/4', 'dev/tcp/di1', 'left'), M('data/lamp', 'dev/rtu/do3')]}
rev = 0
def save(**q):
    global rev, CFG; rev += 1; CFG = {**CFG, **q}; c = dc.check(CFG, dc.DEFAULTS); c['rev'] = rev; json.dump(c, open(f'{T}/etc/data.json', 'w'))
def L(**q): return ask(f'{T}/d', **{'op': 'live', **q})
def val(r): x = L(); return x['values'].get(r, x['bad'].get(r))
def dev(n): d = L()['devices'][n]; return d['ok'], d['text']
def layer(): return start(['-c', f"import asyncio; from pfc200web import modbus, datalayer; modbus.SERIAL={s1!r}; modbus.serial_present=lambda: True; asyncio.run(datalayer.Layer().main())"], PFC200_DATA_SOCKET=f'{T}/d', PFC200_IOD_SOCKET=f'{T}/A/s')
try:
    until('controllers run', lambda: A(op='status')['running'] and B(op='status')['running'] and B(op='status')['modbus']['listening']); check('writer is the data layer', A(op='status')['writer'], 'data')
    save(); d = layer(); until('service answers', lambda: L()['rev'], 1)
    print('--- devices'); until('Modbus RTU', lambda: val('dev/rtu/constant'), 0x1234); until('one bad register does not stop the rest', lambda: dev('tcp'), (False, '1 of 7 variables fail')); check('its reason', val('dev/tcp/nothing'), 'the device answers: illegal data address')
    until('unreachable device', lambda: dev('gone'), (False, 'no connection to 127.0.0.1 port 1: connection refused')); check('switched off', dev('off'), (False, 'switched off'))
    until('mapping -> register', lambda: outword(B, 0), 100); until('mapping <- register', lambda: 1000 < val('data/tank/level') < 4000)
    print('--- modules'); check('output is off', output(A, 0), 0); L(op='write', values={'data/tank/pump': True}); until('global variable -> output', lambda: output(A, 0), 1); until('inverted', lambda: output(A, 1), 1)
    seen = set(); [(seen.add(val('data/raw')), time.sleep(0.1)) for _ in range(12)]; check('input -> number', seen, {0, 1}); check('source missing: output off', output(A, 2), 0); check('and the mapping says why', 'connection refused' in L()['maps'][6]['text'])
    until('device -> output, without a global variable', lambda: any(output(A, 3) for _ in range(12) if not time.sleep(0.05))); L(op='write', values={'data/lamp': True}); until('one variable to two devices, TCP', lambda: output(B, 0), 1); until('and RTU', lambda: output(B, 2), 1)
    print('--- writing'); e = lambda **v: L(op='write', values={k.replace('__', '/'): x for k, x in v.items()}).get('error')
    check('driven variable', e(data__tank__level=5), 'tank/level is set by mapping 2'); check('unknown', e(data__no=5), 'no: this global variable does not exist'); check('wrong kind', e(data__raw2=1, data__tank__pump='maybe'), 'raw2: this global variable does not exist'); check('text for a number', e(data__list__0='abc'), 'list/0: "abc" is not a number'); check('read only', e(dev__tcp__ai1=1), 'tcp/ai1: this variable can only be read'); check('does not fit', 'does not fit' in e(dev__tcp__ao2=5000)); check('module outputs only by mapping', 'mapping' in e(io__3__out__1=1))
    check('all or nothing', (e(data__text='new', data__no=1) is not None, val('data/text')), (True, 'x')); check('register with factor', e(dev__tcp__ao2=-1.5), None); until('arrives as raw number', lambda: outword(B, 1), 0xfff1); until('and is read back', lambda: val('dev/tcp/ao2'), -1.5)
    check('bit in a register', e(dev__tcp__bit9=True), None); until('is set', lambda: output(B, 9), 1); check('the other bits stay', output(B, 0), 1)
    print('--- MQTT'); got = {}; c = paho.Client(paho.CallbackAPIVersion.VERSION2); c.on_message = lambda c, u, m: got.__setitem__(m.topic, m.payload.decode()); c.connect('127.0.0.1', 11883); c.subscribe('t/n/#'); c.loop_start()
    G = lambda t: json.loads(got[f't/n/{t}']); until('whole object', lambda: G('data')['tank']['set point'], 100); until('one value', lambda: G('data/tank/pump'), True); until('device', lambda: (G('devices/rtu')['online'], G('devices/rtu')['values']['constant']), (True, 0x1234)); check('status', G('data-status'), {'online': True})
    c.publish('t/n/data/set', '{"tank": {"set point": 200}, "list": [5]}', 1); until('part of the object', lambda: (outword(B, 0), G('data')['list']), (200, [5, 2])); check('answer', G('data-reply'), {'topic': 'data/set', 'ok': True}); c.publish('t/n/data/tank/set point/set', '300', 1); until('one variable', lambda: outword(B, 0), 300)
    c.publish('t/n/data/tank/set', '{"pump": false}', 1); until('one branch', lambda: output(A, 0), 0); c.publish('t/n/devices/tcp/ao2/set', '7', 1); until('variable of a device', lambda: outword(B, 1), 70); c.publish('t/n/data/tank/level/set', '1', 1); until('refused with a reason', lambda: G('data-reply').get('error'), 'tank/level is set by mapping 2')
    c.publish('t/n/data/raw/set', '1', 1, True); c.publish('t/n/data/text/set', 'hello', 1); until('plain text', lambda: val('data/text'), 'hello')
    print('--- failures'); B(op='config', set={'modbus': False}); until('device lost', lambda: dev('tcp')[0], False); until('the output that depends on it goes off', lambda: [output(A, 3) for _ in range(8) if not time.sleep(0.05)], [0] * 8); L(op='write', values={'data/tank/set point': 400})
    B(op='config', set={'modbus': True}); until('device is back', lambda: L()['devices']['tcp']['connected'], t=15); until('and gets the newest value', lambda: outword(B, 0), 400); until('coil again', lambda: output(B, 0), 1)
    save(maps=[*CFG['maps'][:6], {**CFG['maps'][7], 'fault': 'hold'}, *CFG['maps'][8:]], globals=GLOBALS.replace('"raw": 0', '"raw": 0, "new": 5')); check('reload', L(op='reload'), {}); check('live values stay, new ones start', (val('data/tank/set point'), val('data/new')), (400, 5))
    until('input is on', lambda: output(A, 3), 1); B(op='config', set={'modbus': False}); time.sleep(1.5); a = [output(A, 3) for _ in range(20) if not time.sleep(0.05)]; check('hold: the last value stays', len(set(a)), 1); B(op='config', set={'modbus': True})
    A(op='manual', id='x', start=True); until('manual mode: mapping says why', lambda: 'manual mode is on' in L()['maps'][2]['text']); A(op='manual_end', id='x'); L(op='write', values={'data/tank/pump': True}); until('works again', lambda: output(A, 0), 1)
    if EIP:
        print('--- EtherNet/IP'); B(op='config', set={'writer': 'eip'}); ed = {'name': 'eip', 'kind': 'eip', 'host': '127.0.0.1', 'output': 101, 'output_size': 6, 'input': 104, 'input_size': 16, 'config': 100, 'rpi_ms': 20, 'variables': [{'name': 'status', 'area': 'in', 'type': 'uint8', 'address': 0}, {'name': 'ai1', 'area': 'in', 'type': 'uint16', 'address': 1}, {'name': 'ao1', 'area': 'out', 'type': 'int16', 'address': 0}, {'name': 'do2', 'area': 'out', 'type': 'bool', 'address': 4, 'bit': 1}]}
        save(devices=[ed], maps=[M('data/lamp', 'dev/eip/do2'), M('data/tank/set point', 'dev/eip/ao1'), M('data/tank/level', 'dev/eip/ai1', 'left')]); L(op='reload'); until('connected', lambda: dev('eip'), (True, 'running')); until('digital output', lambda: output(B, 1), 1); until('analog output', lambda: outword(B, 0), 400); until('input', lambda: 1000 < val('data/tank/level') < 4000); check('status byte', val('dev/eip/status'), 0)
        save(maps=CFG['maps'][1:]); L(op='reload'); until('without its mapping the output goes off', lambda: output(B, 1), 0); check('the connection stayed', L()['devices']['eip']['failed'], 0)
        B(op='config', set={'eip': False}); until('adapter gone', lambda: dev('eip')[0], False); B(op='config', set={'eip': True}); until('back by itself', lambda: dev('eip')[0], t=20); until('output is there again', lambda: outword(B, 0), 400)
    print('--- end'); save(maps=[M('data/tank/pump', 'io/3/out/1')]); L(op='reload'); until('output on', lambda: output(A, 0), 1); d.kill(); until('service killed: output off', lambda: output(A, 0), 0, 9)
    d = layer(); L2 = lambda: L(op='write', values={'data/tank/pump': True}); until('started again', lambda: L2(), {}); until('output on', lambda: output(A, 0), 1); d.send_signal(signal.SIGTERM); check('ends cleanly', d.wait(10), 0); until('output off at once', lambda: output(A, 0), 0, 0.5); time.sleep(0.3); check('MQTT says offline', G('data-status'), {'online': False}); check('stored commands were ignored', G('data')['raw'] in (0, 1))
finally:
    for p in procs: p.terminate()
print(f'\n{bad} failures'); sys.exit(bool(bad))
