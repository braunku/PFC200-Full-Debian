#!/usr/bin/env python3
"""Tests the MQTT bridge with simulated modules and a private broker. Touches no real output and no system setting.
Needs mosquitto, python3-paho-mqtt and the packages pfc200-kbus and pfc200-web, so run it on the controller:
  scp test/mqtt.py test/data/modules.json kurt@controller:/tmp/ && ssh kurt@controller python3 /tmp/mqtt.py /tmp/modules.json"""
import json, os, socket, subprocess, sys, tempfile, time
import paho.mqtt.client as paho

D = tempfile.mkdtemp(); PORT = 18831; P = 'plant/line1/node1'
MODULES = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), 'data/modules.json')
ENV = {**os.environ, 'PFC200_IOD_SOCKET': f'{D}/iod.sock', 'PFC200_IOD_CONFIG': f'{D}/io.json', 'PFC200_ETC': D, 'PFC200_MQTT_STATE': f'{D}/state.json',
       'PFC200_SWITCH': f'{D}/switch', 'PFC200_LEDS': f'{D}/leds', 'PFC200_PANEL_RUN': f'{D}/panel', 'PATH': f'{D}:' + os.environ['PATH']}
bad = 0; got = {}; replies = []; running = {}

def check(what, ok, info=''):
    global bad; bad += not ok; print('ok  ' if ok else 'FAIL', what, '' if ok else info, flush=True)
def wait(f, t=6):
    end = time.time() + t
    while time.time() < end:
        try:
            if f(): return True
        except (KeyError, TypeError): pass
        time.sleep(0.05)
    return False
def start(name, *cmd): running[name] = subprocess.Popen(cmd, env=ENV, stdout=open(f'{D}/{name}.log', 'a'), stderr=subprocess.STDOUT)
def stop(name, sig=15): p = running.pop(name); p.send_signal(sig); p.wait(10)
def broker(): start('broker', '/usr/sbin/mosquitto', '-c', f'{D}/m.conf'); time.sleep(1)
def bridge(**c): json.dump({'port': PORT, 'base': 'plant/line1', 'node': 'node1', 'interval_ms': 100, 'loss_s': 2, **c}, open(f'{D}/mqtt.json', 'w')); start('bridge', sys.executable, '-m', 'pfc200web.mqtt')
def iod(**q):
    with socket.socket(socket.AF_UNIX) as s: s.connect(ENV['PFC200_IOD_SOCKET']); f = s.makefile('rw'); f.write(json.dumps(q) + '\n'); f.flush(); return json.loads(f.readline())
def send(topic, value, retain=False):
    """-> the bridge's answer"""
    n = len(replies); c.publish(f'{P}/{topic}', value if isinstance(value, str) else json.dumps(value), 1, retain); wait(lambda: len(replies) > n, 4); return replies[-1] if len(replies) > n else None
def message(cl, u, m):
    t = m.topic[len(P) + 1:]
    if t == 'get' or t.endswith('/set'): return          # our own messages
    v = json.loads(m.payload) if m.payload else None
    if t == 'reply': replies.append(v)
    else: got[t] = v

open(f'{D}/switch', 'w').write('stop'); open(f'{D}/systemctl', 'w').write('#!/bin/sh\n'); os.chmod(f'{D}/systemctl', 0o755)      # no real switch, LED or service
open(f'{D}/m.conf', 'w').write(f'listener {PORT} 127.0.0.1\nallow_anonymous true\n')
try:
    broker(); start('iod', '/usr/sbin/pfc200-iod', '--simulate', MODULES); time.sleep(2)
    c = paho.Client(paho.CallbackAPIVersion.VERSION2); c.on_message = message; c.on_connect = lambda *a: c.subscribe(f'{P}/#', 1); c.reconnect_delay_set(1, 1)
    c.connect('127.0.0.1', PORT); c.loop_start(); bridge()
    check('status says online and writable', wait(lambda: got['status']['online'] and got['status']['writable'], 15), got.get('status'))
    wait(lambda: 'health' in got and 'io' in got)
    l = got['modules']['modules']; check('module list', [m['type'] for m in l] == ['DI', 'DI', 'DO', 'DO', 'AI', 'AI', 'AO'] and l[4]['article'] == '750-455' and l[4]['unit'] == 'mA' and l[0]['data'] == 'boolean' and l[6]['data'] == 'number', l)
    check('health has state, processor and checks', {'state', 'cpu_percent', 'checks', 'network'} <= set(got['health']), got['health'])
    check('digital inputs are booleans', all(isinstance(v, bool) for v in got['modules/1']['inputs'].values()) and len(got['modules/1']['inputs']) == 8, got['modules/1'])
    check('analog inputs are real values with raw values beside them', isinstance(got['modules/5']['inputs']['1'], float) and isinstance(got['modules/5']['raw_inputs']['1'], int), got['modules/5'])
    check('one topic for each channel', got.get('modules/3/outputs/1') is False)
    check('write one channel', (send('modules/3/outputs/1/set', 'true') or {}).get('ok') and wait(lambda: got['modules/3/outputs/1'] is True), replies[-1:])
    check('ON and 0 are understood', send('modules/3/outputs/2/set', 'ON')['ok'] and send('modules/3/outputs/1/set', '0')['ok'] and wait(lambda: got['modules/3']['outputs']['2'] and not got['modules/3']['outputs']['1']))
    check('write a module, answer carries the id', send('modules/3/set', {'outputs': {'1': True, '8': True}, 'id': 7}) == {'topic': 'modules/3/set', 'id': 7, 'ok': True} and wait(lambda: got['io']['modules']['3']['outputs']['8']))
    check('write several modules', send('io/set', {'modules': {'4': {'outputs': {'4': True}}, '7': {'outputs': {'1': 5}}}})['ok'] and wait(lambda: got['modules/4']['outputs']['4'] and abs(got['modules/7']['outputs']['1'] - 5) < 0.01), got.get('modules/7'))
    check('raw analog write', send('modules/7/set', {'raw_outputs': {'2': 1234}})['ok'] and wait(lambda: got['modules/7']['raw_outputs']['2'] == 1234))
    for t, v in (('modules/7/outputs/1/set', '99'), ('modules/7/outputs/1/set', 'true'), ('modules/3/outputs/9/set', 'true'), ('modules/3/outputs/1/set', '2'), ('modules/1/outputs/1/set', 'true'), ('modules/9/set', '{"outputs":{"1":true}}'), ('io/set', '[1]'), ('modules/3/set', '{'), ('modules/3/set', '{"outputs":{}}'), ('modules/7/outputs/1/set', 'NaN'), ('get', 'x')):
        r = send(t, v); check(f'refused with a reason: {t} {v}', bool(r) and r['ok'] is False and bool(r['error']), r)
    before = got['modules/4']['outputs']['1']; r = send('io/set', {'modules': {'4': {'outputs': {'1': True}}, '9': {'outputs': {'1': True}}}}); time.sleep(0.4)
    check('one wrong item: nothing is written', r['ok'] is False and got['modules/4']['outputs']['1'] == before)
    check('get modules', len(send('get', 'modules')['data']['modules']) == 7)
    check('switch and LEDs are published', got['panel']['switch'] == {'position': 'stop', 'mode': 'remote', 'run': True, 'rst': False} and got['panel/switch'] == 'stop' and got['panel/run'] is True and got['panel/leds/u7'] == 'off', got.get('panel'))
    r = send('panel/leds/u1/set', 'red'); check('LEDs in local mode: refused', r['ok'] is False and 'local' in r['error'], r); iod(op='config', set={'leds': 'remote', 'gate': ['outputs']})
    check('LED red, plain and as JSON', send('panel/leds/u1/set', 'red')['ok'] and send('panel/set', {'leds': {'u2': 'green-blink', 'u3': 3}})['ok'] and wait(lambda: (got['panel/leds/u1'], got['panel/leds/u2'], got['panel/leds/u3']) == ('red', 'green-blink', 'orange')), replies[-1:])
    for t, v in (('panel/leds/u8/set', 'red'), ('panel/leds/u1/set', 'pink'), ('panel/run/set', '7'), ('panel/set', '{"x":1}')): r = send(t, v); check(f'refused: {t} {v}', bool(r) and r['ok'] is False, r)
    send('modules/3/outputs/1/set', 'true'); check('STOP: outputs off, writes refused with the reason', send('panel/run/set', 'false')['ok'] and wait(lambda: got['status'].get('reason') == 'the controller is at STOP' and got['modules/3']['outputs']['1'] is False) and send('modules/3/outputs/1/set', 'true')['ok'] is False, got['status'])
    check('RUN by the same way', send('panel/run/set', 'true')['ok'] and wait(lambda: got['status']['writable'] and got['panel/run'] is True)); iod(op='config', set={'switch': 'local'}); r = send('panel/run/set', 'true'); check('switch in local mode: refused', r['ok'] is False, r)
    open(f'{D}/switch', 'w').write('run'); check('switch turned: RUN', wait(lambda: got['panel/run'] is True and got['panel/switch'] == 'run')); iod(op='config', set={'switch': 'remote', 'gate': [], 'leds': 'local'}); check('get panel', 'leds' in send('get', 'panel')['data'])
    iod(op='config', set={'writer': 'opcua'}); check('OPC UA chosen: MQTT only reads', wait(lambda: 'OPC UA' in got['status'].get('reason', ''))); iod(op='config', set={'writer': 'auto'}); wait(lambda: got['status']['writable'])
    n = len(replies); c.publish(f'{P}/modules/3/outputs/5/set', 'true', 1, True); time.sleep(1); live = len(replies) - n; stop('bridge'); time.sleep(1)
    check('bridge stopped: offline, outputs off', got['status'] == {'online': False} and iod(op='status')['image']['out'].strip('0') == '', iod(op='status')['image']['out'])
    n = len(replies); bridge(); wait(lambda: got['status']['online']); time.sleep(1); check('a retained write is ignored at the start', live == 1 and len(replies) == n and got['modules/3']['outputs']['5'] is False)
    c.publish(f'{P}/modules/3/outputs/5/set', '', 1, True); time.sleep(0.5)
    iod(op='config', set={'modbus': True, 'port': 15021}); check('Modbus on: status says read only', wait(lambda: got['status']['writable'] is False and 'Modbus' in got['status']['reason']), got['status'])
    r = send('modules/3/outputs/1/set', 'true'); check('Modbus on: write refused', r['ok'] is False and 'Modbus' in r['error'], r); iod(op='config', set={'modbus': False}); wait(lambda: got['status']['writable'])
    send('modules/3/outputs/1/set', 'true'); stop('broker'); time.sleep(1); held = iod(op='status')['image']['out'].strip('0'); time.sleep(3.5)
    check('broker lost: outputs go off after the set time', held and iod(op='status')['image']['out'].strip('0') == '', held)
    got.clear(); broker(); check('connects again and publishes everything', wait(lambda: got['status']['online'] and got['modules/3']['outputs']['1'] is False and got['health'], 40), list(got))
    send('modules/3/outputs/1/set', 'true'); stop('bridge', 9); check('bridge killed: last will and outputs off', wait(lambda: got['status'] == {'online': False}, 12) and wait(lambda: iod(op='status')['image']['out'].strip('0') == ''), got['status'])
    bridge(on_loss='hold', write=True, analog='raw', channels=False); wait(lambda: got['status']['online']); send('modules/3/outputs/1/set', 'true'); check('raw numbers', wait(lambda: isinstance(got['modules/5']['inputs']['1'], int)))
    stop('broker'); time.sleep(4); check('broker lost with “keep”: outputs stay', iod(op='status')['image']['out'].strip('0') != ''); broker()
    stop('bridge'); bridge(write=False); wait(lambda: got['status'].get('reason') == 'writing is switched off'); check('writing off: no answer, no write', send('modules/3/outputs/1/set', 'true') is None and got['modules/3']['outputs']['1'] is False)
except Exception as e: bad += 1; import traceback; traceback.print_exc()
finally:
    for n in list(running): stop(n)
    for n in ('bridge', 'iod'):
        t = open(f'{D}/{n}.log').read()
        if 'Traceback' in t: bad += 1; print(n, t[-2500:])
print(bad, 'failure(s)'); sys.exit(bad > 0)
