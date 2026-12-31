#!/usr/bin/python3
"""Runs the I/O service with simulated modules and checks the Modbus server and manual mode. No hardware needed."""
import json, os, pty, select, tty, socket, struct, subprocess, sys, tempfile, time
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); K = f'{R}/packages/pfc200-kbus'
T = tempfile.mkdtemp(); ptm, pts = pty.openpty(); tty.setraw(pts); tty.setraw(ptm); PORT = 15502; bad = 0
json.dump({'modbus': True, 'port': PORT}, open(f'{T}/io.json', 'w'))
p = subprocess.Popen([sys.executable, f'{K}/usr/sbin/pfc200-iod', '--simulate', f'{R}/test/data/modules.json'],
                     env={**os.environ, 'PYTHONPATH': f'{K}/usr/lib/python3/dist-packages', 'PFC200_IOD_SOCKET': f'{T}/s', 'PFC200_IOD_CONFIG': f'{T}/io.json', 'PFC200_SERIAL': os.ttyname(pts), 'PYTHONDONTWRITEBYTECODE': '1'})

def check(name, got, want):
    global bad; ok = got == want; bad += not ok
    print('ok  ' if ok else 'FAIL', name, '' if ok else f'got {got!r}, want {want!r}')
def api(**q):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(f'{T}/s'); f = s.makefile('rw'); f.write(json.dumps(q) + '\n'); f.flush(); return json.loads(f.readline())
class M:
    def __init__(s): s.s = socket.create_connection(('127.0.0.1', PORT), 3); s.n = 0
    def raw(s, pdu):
        s.n += 1; s.s.sendall(struct.pack('>HHHB', s.n, 0, len(pdu) + 1, 1) + pdu)
        h = s.s.recv(7, socket.MSG_WAITALL); t, _, l, u = struct.unpack('>HHHB', h); assert t == s.n
        return s.s.recv(l - 1, socket.MSG_WAITALL)
    def __call__(s, fc, *w, data=b''): return s.raw(bytes([fc]) + struct.pack(f'>{len(w)}H', *w) + data)
    def regs(s, a, n, fc=3): r = s(fc, a, n); return list(struct.unpack(f'>{n}H', r[2:])) if r[0] == fc else r.hex()
try:
    for _ in range(50):
        time.sleep(0.1)
        try:
            if api(op='status')['running']: break
        except OSError: pass
    m = M()
    check('module list', m.regs(0x2030, 8), [8212, 0x8801, 0x9001, 0x8802, 0x8402, 455, 461, 550])
    check('module list, 65 words', len(m.regs(0x2030, 65)), 65)
    check('image sizes in bits', [m.regs(a, 1)[0] for a in range(0x1022, 0x1026)], [32, 96, 12, 24])
    check('constants', m.regs(0x2000, 9), [0, 0xffff, 0x1234, 0xaaaa, 0x5555, 0x7fff, 0x8000, 0x3fff, 0x4000])
    check('FC4 inputs: 6 analog words + 24 bits', len(m.regs(0, 8, 4)), 8)
    check('FC3 one word too many', m(3, 0, 9).hex(), '8302')
    check('FC6', m(6, 0, 0x1234).hex(), '0600001234'); check('read back', m.regs(0x200, 1), [0x1234])
    check('FC16', m(16, 0, 3, data=b'\x06\xab\xcd\x00\x01\x0f\xff').hex(), '1000000003')
    check('read back, unused bits stay 0', m.regs(0x200, 3), [0xabcd, 1, 0x0fff])
    check('FC16 too long', m(16, 0, 4, data=b'\x08' + bytes(8)).hex(), '9002')
    check('FC5 off', m(5, 0, 0).hex(), '0500000000'); check('coil 0 is bit 0 after the analog words', m.regs(0x202, 1), [0x0ffe])
    check('FC1 read back', m(1, 0x200, 12).hex(), '0102fe0f')
    check('FC15', m(15, 8, 4, data=b'\x01\x05').hex(), '0f00080004'); check('FC15 result', m.regs(0x202, 1), [0x05fe])
    check('FC5 bad value', m(5, 0, 1).hex(), '8503'); check('FC5 beyond the last output', m(5, 12, 0xff00).hex(), '8502')
    check('FC2 24 inputs', m(2, 0, 24)[:2].hex(), '0203'); check('FC2 25 inputs', m(2, 0, 25).hex(), '8202')
    check('FC22', m(22, 0, 0x00ff, 0x1200).hex(), '16000000ff1200'); check('FC22 result', m.regs(0x200, 1), [0x12cd])
    r = m(23, 0x200, 2, 0, 1, data=b'\x02\x77\x88'); check('FC23 write, then read', r.hex(), '170477880001')
    check('FC23 bad read address writes nothing', (m(23, 0x250, 1, 0, 1, data=b'\x02\x00\x00').hex(), m.regs(0x200, 1)), ('9702', [0x7788]))
    check('FC11', m(11)[:3].hex(), '0b0000'); check('unknown function', m(7).hex(), '8701')
    check('short request', m.raw(b'\x03\x00').hex(), '8303'); check('0 registers', m(3, 0, 0).hex(), '8303')
    # watchdog: 0.5 s, retriggered by FC3 only
    m(6, 0x1000, 5); m(6, 0x1001, 1 << 2); check('watchdog not started', m.regs(0x1006, 1), [0]); m(6, 0x1003, 1)
    for _ in range(4): time.sleep(0.25); m.regs(0, 1)
    check('watchdog kept alive', m.regs(0x1006, 1), [1]); check('time fixed while running', m(6, 0x1000, 9).hex(), '8604')
    for _ in range(4): time.sleep(0.2); m(4, 0, 1)
    check('watchdog expired', (m(3, 0, 1).hex(), m(6, 0, 1).hex(), m.regs(0x1006, 1)), ('8304', '8604', [2]))
    m(6, 0x1003, 2); check('restarted, outputs were cleared', m.regs(0x200, 3), [0, 0, 0])
    m(6, 0x1005, 0xaaaa); m(6, 0x1005, 0x5555); check('watchdog stopped', m.regs(0x1006, 1), [0])
    # manual mode
    check('write without manual mode', 'error' in api(op='write', id='a', bit=0, value=1), True)
    m(6, 0, 7); check('manual on', api(op='manual', id='a', start=1), {}); check('second browser refused', 'error' in api(op='manual', id='b', start=1), True)
    check('Modbus write refused', m(6, 0, 1).hex(), '8606'); api(op='write', id='a', bit=11, value=1); api(op='write', id='a', word=1, value=500)
    check('manual values', m.regs(0x200, 3), [7, 500, 0x0800]); api(op='manual_end', id='a'); check('manual off clears outputs', m.regs(0x200, 3), [0, 0, 0])
    m(6, 0, 9); m(6, 0x2040, 0x55aa); time.sleep(1); m = M(); check('reset clears outputs', m.regs(0x200, 1), [0])
    # Modbus RTU next to TCP, on a pseudo terminal
    def crc(d):
        c = 0xffff
        for b in d:
            c ^= b
            for _ in range(8): c = c >> 1 ^ 0xa001 if c & 1 else c >> 1
        return struct.pack('<H', c)
    def rtu(h, unit=3, wait=0.3, before=b'', split=0):
        d = bytes([unit]) + bytes.fromhex(h); d = before + d + crc(d)
        if split: os.write(ptm, d[:split]); time.sleep(0.02)
        os.write(ptm, d[split:]); r = b''
        while select.select([ptm], [], [], wait)[0]: r += os.read(ptm, 300)
        return r[1:-2].hex() if r and crc(r[:-2]) == r[-2:] else r.hex()
    s = api(op='config', set={'rtu': True, 'unit': 3}); check('RTU on, TCP stays on', (s['rtu']['listening'], s['modbus']['listening'], s['rtu']['error']), (True, True, None))
    m = M(); m(6, 0x200, 0x55)
    check('RTU FC3', rtu('0302000001'), '03020055'); check('RTU FC16', rtu('10020000010200aa'), '1002000001'); check('RTU FC23 in two pieces', rtu('17020000010200000102 0042', split=7), '17020042')
    check('RTU other unit: silence', rtu('0302000001', unit=4), ''); check('RTU after other units\' traffic', rtu('0302000001', before=bytes.fromhex('04030200aa1122')), '03020042')
    check('RTU broadcast writes, no answer', (rtu('0602000007', unit=0), m.regs(0x200, 1)), ('', [7])); check('RTU exception', rtu('03ff000001'), '8302'); check('RTU unknown function', rtu('07'), '8701')
    # MQTT may write only when Modbus is off
    api(op='status', lease=5); check('MQTT refused while Modbus is on', 'Modbus' in api(op='mqtt_write', items=[{'bit': 0, 'value': 1}]).get('error', ''), True)
    api(op='config', set={'modbus': False}); check('RTU alone still blocks MQTT', 'error' in api(op='mqtt_write', items=[{'bit': 0, 'value': 1}]), True); check('output kept, RTU is still on', api(op='status')['image']['out'][:4], '0700')
    api(op='config', set={'rtu': False}); check('Modbus off clears outputs', int(api(op='status')['image']['out'], 16), 0)
    api(op='status', lease=0.6); check('MQTT write', api(op='mqtt_write', items=[{'bit': 1, 'value': True}, {'word': 0, 'value': 300}]), {}); check('MQTT result', api(op='status')['image']['out'], '2c0100000200')
    check('MQTT bad item changes nothing', ('error' in api(op='mqtt_write', items=[{'bit': 0, 'value': 1}, {'bit': 99, 'value': 1}]), api(op='status')['image']['out']), (True, '2c0100000200'))
    time.sleep(0.9); check('MQTT connection lost: outputs off', int(api(op='status')['image']['out'], 16), 0)
    try: M(); check('server off', 'connected', 'refused')
    except OSError: check('server off', 1, 1)
    check('setting saved', json.load(open(f'{T}/io.json'))['modbus'], False)
finally:
    p.terminate(); print('exit code', p.wait(5))
print(f'{bad} failure(s)'); sys.exit(bool(bad))
