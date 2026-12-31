#!/usr/bin/env python3
"""Tests Sparkplug B with simulated modules and a private Mosquitto. The messages are read and written with Google's protobuf
library and the official format definition, not with our own code. Needs mosquitto, protoc, python3-paho-mqtt and python3-protobuf:
  curl -O https://raw.githubusercontent.com/eclipse-tahu/tahu/master/sparkplug_b/sparkplug_b.proto; test/sparkplug.py sparkplug_b.proto"""
import json, os, shutil, socket, subprocess, sys, tempfile, time
import paho.mqtt.client as paho
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); D = tempfile.mkdtemp(); PORT = 18841; bad = 0; running = {}; got = []
shutil.copy(sys.argv[1], f'{D}/sparkplug_b.proto'); subprocess.run(['protoc', f'-I{D}', f'--python_out={D}', f'{D}/sparkplug_b.proto'], check=True); sys.path.insert(0, D)
import sparkplug_b_pb2 as pb
Payload = pb.Payload; LIB = ':'.join(f'{R}/packages/{p}/usr/lib/python3/dist-packages' for p in ('pfc200-kbus', 'pfc200-web'))
ENV = {**os.environ, 'PYTHONPATH': LIB, 'PYTHONDONTWRITEBYTECODE': '1', 'PFC200_IOD_SOCKET': f'{D}/s', 'PFC200_IOD_CONFIG': f'{D}/io.json', 'PFC200_ETC': D, 'PFC200_MQTT_STATE': f'{D}/state.json', 'PFC200_SWITCH': f'{D}/switch', 'PFC200_LEDS': f'{D}/leds', 'PFC200_PANEL_RUN': f'{D}/panel'}
B = 'spBv1.0/plant'

def check(what, ok, info=''):
    global bad; bad += not ok; print('ok  ' if ok else 'FAIL', what, '' if ok else info, flush=True)
def wait(f, t=8):
    end = time.time() + t
    while time.time() < end:
        if f(): return True
        time.sleep(0.05)
    return False
def start(name, *cmd): running[name] = subprocess.Popen(cmd, env=ENV, stdout=open(f'{D}/{name}.log', 'a'), stderr=subprocess.STDOUT)
def stop(name, sig=15): p = running.pop(name); p.send_signal(sig); p.wait(10)
def bridge(**c): json.dump({'port': PORT, 'interval_ms': 100, 'loss_s': 5, 'node': 'node1', 'sparkplug': True, 'sp_group': 'plant', **c}, open(f'{D}/mqtt.json', 'w')); start('bridge', sys.executable, '-m', 'pfc200web.mqtt')
def iod(**q):
    with socket.socket(socket.AF_UNIX) as s: s.connect(f'{D}/s'); f = s.makefile('rw'); f.write(json.dumps(q) + '\n'); f.flush(); return json.loads(f.readline())
def message(cl, u, m):
    if m.topic.split('/')[0] != 'spBv1.0': got.append((m.topic, m.payload, m)); return
    if '/STATE/' in m.topic or 'CMD' in m.topic: return
    p = Payload(); p.ParseFromString(m.payload); assert p.IsInitialized(); got.append((m.topic, p, m))
def val(m): return None if m.is_null else getattr(m, m.WhichOneof('value'))
def last(topic, name=None):
    for t, p, _ in reversed(got):
        if t == f'{B}/{topic}':
            if name is None: return p
            for m in p.metrics:
                if m.name == name: return val(m)
def command(topic, **metrics):
    p = Payload(); p.timestamp = int(time.time() * 1000)
    for k, v in metrics.items():
        m = p.metrics.add(); m.name = k
        if isinstance(v, bool): m.datatype = pb.Boolean; m.boolean_value = v
        elif isinstance(v, float): m.datatype = pb.Double; m.double_value = v
        elif isinstance(v, int): m.datatype = pb.Int32; m.int_value = v
        else: m.datatype = pb.String; m.string_value = v
    c.publish(f'{B}/{topic}', p.SerializeToString(), 0)
def state(on): c.publish('spBv1.0/STATE/scada', json.dumps({'online': on, 'timestamp': int(time.time() * 1000)}), 1, True)
def topics(): return [t.split('/', 2)[2] for t, _, _ in got if t.startswith(B)]

open(f'{D}/switch', 'w').write('run'); open(f'{D}/m.conf', 'w').write(f'listener {PORT} 127.0.0.1\nallow_anonymous true\n')
try:
    start('broker', '/usr/sbin/mosquitto', '-c', f'{D}/m.conf'); start('iod', sys.executable, f'{R}/packages/pfc200-kbus/usr/sbin/pfc200-iod', '--simulate', f'{R}/test/data/modules.json'); time.sleep(2)
    c = paho.Client(paho.CallbackAPIVersion.VERSION2); c.on_message = message; c.connect('127.0.0.1', PORT); c.subscribe('#', 1); c.loop_start(); bridge(json=False)
    check('births: node first, then the seven modules', wait(lambda: len(topics()) >= 8) and topics()[:8] == ['NBIRTH/node1'] + [f'DBIRTH/node1/module{i}' for i in range(1, 8)], topics()[:9])
    check('sequence numbers 0 to 7', [p.seq for _, p, _ in got[:8]] == list(range(8))); check('nothing is retained, QoS 0', not any(m.retain or m.qos for _, _, m in got))
    check('bdSeq and rebirth metric', last('NBIRTH/node1', 'bdSeq') is not None and last('NBIRTH/node1', 'Node Control/Rebirth') is False)
    b = {m.name: m for m in last('DBIRTH/node1/module7').metrics}; check('analog output: Double with unit', b['outputs/1'].datatype == pb.Double and list(b['outputs/1'].properties.keys) == ['engUnit'] and b['outputs/1'].properties.values[0].string_value == 'V', b.get('outputs/1'))
    b = {m.name: m for m in last('DBIRTH/node1/module1').metrics}; check('digital input: Boolean', b['inputs/1'].datatype == pb.Boolean and b['inputs/1'].WhichOneof('value') == 'boolean_value')
    check('no normal topics when they are off', all(t.startswith('spBv1.0') for t, _, _ in got))
    command('DCMD/node1/module3', **{'outputs/1': True, 'outputs/8': True}); check('DCMD sets outputs, DDATA reports them', wait(lambda: last('DDATA/node1/module3', 'outputs/1') is True and last('DDATA/node1/module3', 'outputs/8') is True))
    check('only changes are sent', {m.name for m in last('DDATA/node1/module3').metrics} == {'outputs/1', 'outputs/8'})
    command('DCMD/node1/module7', **{'outputs/1': 5.0}); check('analog output', wait(lambda: abs((last('DDATA/node1/module7', 'outputs/1') or 0) - 5) < 0.01))
    command('DCMD/node1/module4', **{'outputs/2': 1}); check('integer for a digital output', wait(lambda: last('DDATA/node1/module4', 'outputs/2') is True))
    command('DCMD/node1/module3', **{'outputs/2': True, 'type': 'x'}); time.sleep(0.5); check('one wrong metric: nothing is written', last('DDATA/node1/module3', 'outputs/2') is None)
    c.publish(f'{B}/DCMD/node1/module3', b'\xff\xff\xff', 0); c.publish(f'{B}/NCMD/node1', b'garbage', 0); time.sleep(0.5); check('damaged commands do no harm', running['bridge'].poll() is None)
    iod(op='config', set={'leds': 'remote'}); command('NCMD/node1', **{'panel/leds/u1': 'red'}); check('LED by NCMD', wait(lambda: last('NDATA/node1', 'panel/leds/u1') == 'red'))
    n = len(got); command('NCMD/node1', **{'Node Control/Rebirth': True}); check('rebirth on request', wait(lambda: sum('BIRTH' in t for t, _, _ in got[n:]) == 8)); s = [p.seq for t, p, _ in got[[i for i, x in enumerate(got) if 'NBIRTH' in x[0]][-1]:]]; check('sequence without gaps after it', s == [i % 256 for i in range(len(s))], s)
    n = len(got)
    for i in range(300): command('DCMD/node1/module3', **{'outputs/3': i % 2 == 0}); time.sleep(0.12)
    s = [p.seq for t, p, _ in got if 'DEATH' not in t]; f = [(a, b) for a, b in zip(s, s[1:]) if b != (a + 1) % 256 and b != 0]; check(f'{len(s)} messages, sequence wraps at 256', len(got) - n > 260 and 255 in s and not f, (len(s), f[:3]))
    old = last('NBIRTH/node1', 'bdSeq'); command('DCMD/node1/module3', **{'outputs/1': True}); time.sleep(0.4); stop('bridge', 9); check('killed: NDEATH as last will with the same bdSeq', wait(lambda: 'NDEATH/node1' in topics(), 15) and last('NDEATH/node1', 'bdSeq') == old)
    check('its outputs go off', wait(lambda: not any(bytes.fromhex(iod(op='status')['image']['out'])), 8)); got.clear()
    bridge(json=True, sp_host='scada'); check('primary host never seen: no birth, normal topics work', wait(lambda: any(t == 'pfc200/node1/status' for t, _, _ in got)) and not time.sleep(1.5) and not topics(), topics())
    state(True); check('host online: births', wait(lambda: len(topics()) >= 8)); old = last('NBIRTH/node1', 'bdSeq'); state(False); check('host offline: NDEATH', wait(lambda: 'NDEATH/node1' in topics())); got.clear(); time.sleep(2); check('and silence', not topics(), topics())
    state(True); check('host back: birth with a new bdSeq', wait(lambda: last('NBIRTH/node1', 'bdSeq') not in (None, old)))
    s = json.load(open(f'{D}/state.json')); check('state file', wait(lambda: json.load(open(f'{D}/state.json'))['sparkplug']['born']), s); stop('bridge'); check('normal end: NDEATH', wait(lambda: 'NDEATH/node1' in topics()))
    got.clear(); bridge(json=False, write=False); wait(lambda: len(topics()) >= 8); command('DCMD/node1/module3', **{'outputs/1': True}); time.sleep(0.6); check('writing off', last('DDATA/node1/module3', 'outputs/1') is None and not any(bytes.fromhex(iod(op='status')['image']['out'])))
except Exception: bad += 1; import traceback; traceback.print_exc()
finally:
    for n in list(running): stop(n)
    t = open(f'{D}/bridge.log').read()
    if 'Traceback' in t: bad += 1; print(t[-2500:])
print(bad, 'failure(s)'); sys.exit(bad > 0)
