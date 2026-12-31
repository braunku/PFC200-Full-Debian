#!/usr/bin/python3
"""Runs the I/O service with simulated modules and a simulated front panel. Checks Modbus, manual mode, the switch, the
LEDs and EtherNet/IP. No hardware needed."""
import asyncio, json, os, pty, select, tty, socket, struct, subprocess, sys, tempfile, time
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); K = f'{R}/packages/pfc200-kbus'
T = tempfile.mkdtemp(); ptm, pts = pty.openpty(); tty.setraw(pts); tty.setraw(ptm); PORT = 15502; bad = 0
json.dump({'modbus': True, 'port': PORT}, open(f'{T}/io.json', 'w'))
def switch(t): open(f'{T}/switch.new', 'w').write(t); os.replace(f'{T}/switch.new', f'{T}/switch')
switch('stop')
for n in ('run', 'ms', 'ns', *(f'u{i}' for i in range(1, 8))):
    for c in ('green', 'red'): os.makedirs(f'{T}/leds/pca955x:{n}-{c}')
os.mkdir(f'{T}/bin'); open(f'{T}/bin/systemctl', 'w').write(f'#!/bin/sh\necho "$@" >> {T}/systemctl\ncase $1 in is-active) echo active;; is-enabled) echo enabled;; esac\n'); os.chmod(f'{T}/bin/systemctl', 0o755)
def led(n): return ''.join(c[0] for c in ('green', 'red') if open(f'{T}/leds/pca955x:{n}-{c}/brightness').read() != '0') or '-'
def ctl():
    try: t = open(f'{T}/systemctl').read(); os.unlink(f'{T}/systemctl')
    except FileNotFoundError: return []
    return sorted(l for l in t.split('\n') if '--no-block' in l)
p = subprocess.Popen([sys.executable, f'{K}/usr/sbin/pfc200-iod', '--simulate', f'{R}/test/data/modules.json'],
                     env={**os.environ, 'PYTHONPATH': f'{K}/usr/lib/python3/dist-packages', 'PFC200_IOD_SOCKET': f'{T}/s', 'PFC200_IOD_CONFIG': f'{T}/io.json', 'PFC200_SERIAL': os.ttyname(pts), 'PFC200_SWITCH': f'{T}/switch', 'PFC200_LEDS': f'{T}/leds', 'PFC200_PANEL_RUN': f'{T}/panel', 'PFC200_EIP_PORT': '44919', 'PFC200_EIP_IO_PORT': '2229', 'PATH': f'{T}/bin:' + os.environ['PATH'], 'PYTHONDONTWRITEBYTECODE': '1'})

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
    check('FC3 behind the last module: 0', (len(m.regs(0, 125)), m.regs(0, 125)[8:], m.regs(0x200, 125)[3:]), (125, [0] * 117, [0] * 122)); check('FC3 beyond the area', m(3, 0x200, 125)[:1].hex() + m(3, 0x2f0, 17).hex(), '038302')
    check('FC6', m(6, 0, 0x1234).hex(), '0600001234'); check('read back', m.regs(0x200, 1), [0x1234])
    check('FC16', m(16, 0, 3, data=b'\x06\xab\xcd\x00\x01\x0f\xff').hex(), '1000000003')
    check('read back, unused bits stay 0', m.regs(0x200, 3), [0xabcd, 1, 0x0fff])
    check('FC16 too long', m(16, 0, 4, data=b'\x08' + bytes(8)).hex(), '9002')
    check('FC5 off', m(5, 0, 0).hex(), '0500000000'); check('coil 0 is bit 0 after the analog words', m.regs(0x202, 1), [0x0ffe])
    check('FC1 read back', m(1, 0x200, 12).hex(), '0102fe0f')
    check('FC15', m(15, 8, 4, data=b'\x01\x05').hex(), '0f00080004'); check('FC15 result', m.regs(0x202, 1), [0x05fe])
    check('FC5 bad value', m(5, 0, 1).hex(), '8503'); check('FC5 beyond the last output', m(5, 12, 0xff00).hex(), '8502')
    check('FC2 24 inputs', m(2, 0, 24)[:2].hex(), '0203'); check('FC2 behind the last input: 0', m(2, 0, 512)[5:].hex(), '00' * 61); check('FC1 behind the last output: 0', m(1, 0x200, 512).hex(), '0140' + m(1, 0x200, 12)[2:].hex() + '00' * 62); check('FC1 beyond the area', m(1, 0x3f8, 9).hex(), '8102')
    check('FC22', m(22, 0, 0x00ff, 0x1200).hex(), '16000000ff1200'); check('FC22 result', m.regs(0x200, 1), [0x12cd])
    r = m(23, 0x200, 2, 0, 1, data=b'\x02\x77\x88'); check('FC23 write, then read', r.hex(), '170477880001')
    check('FC23 bad read address writes nothing', (m(23, 0x300, 1, 0, 1, data=b'\x02\x00\x00').hex(), m.regs(0x200, 1)), ('9702', [0x7788]))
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
    api(op='status', source='mqtt', lease=5); check('MQTT refused while Modbus is on', 'Modbus' in api(op='source_write', source='mqtt', items=[{'bit': 0, 'value': 1}]).get('error', ''), True)
    api(op='config', set={'modbus': False}); check('RTU alone still blocks MQTT', 'error' in api(op='source_write', source='mqtt', items=[{'bit': 0, 'value': 1}]), True); check('output kept, RTU is still on', api(op='status')['image']['out'][:4], '0700')
    api(op='config', set={'rtu': False}); check('Modbus off clears outputs', int(api(op='status')['image']['out'], 16), 0)
    api(op='status', source='mqtt', lease=0.6); check('MQTT write', api(op='source_write', source='mqtt', items=[{'bit': 1, 'value': True}, {'word': 0, 'value': 300}]), {}); check('MQTT result', api(op='status')['image']['out'], '2c0100000200')
    check('MQTT bad item changes nothing', ('error' in api(op='source_write', source='mqtt', items=[{'bit': 0, 'value': 1}, {'bit': 99, 'value': 1}]), api(op='status')['image']['out']), (True, '2c0100000200'))
    time.sleep(0.9); check('MQTT connection lost: outputs off', int(api(op='status')['image']['out'], 16), 0)
    try: M(); check('server off', 'connected', 'refused')
    except OSError: check('server off', 1, 1)
    check('setting saved', json.load(open(f'{T}/io.json'))['modbus'], False)

    # who writes
    api(op='status', source='mqtt', lease=30); api(op='status', source='opcua', lease=30); w = lambda src, v=1: api(op='source_write', source=src, items=[{'bit': 0, 'value': v}]).get('error')
    check('automatic: MQTT writes when nothing else is on', (w('mqtt'), bool(w('opcua'))), (None, True))
    s = api(op='config', set={'opcua': True}); check('OPC UA on: it writes, MQTT reads, outputs were cleared', (s['writer'], int(s['image']['out'], 16), w('opcua'), w('mqtt')), ('opcua', 0, None, 'OPC UA sets the outputs'))
    s = api(op='config', set={'writer': 'mqtt', 'modbus': True}); m = M(); check('chosen by hand: MQTT writes although Modbus is on', (w('mqtt'), m(6, 0x200, 1).hex()), (None, '8606'))
    api(op='config', set={'writer': 'auto', 'opcua': False}); check('automatic again: Modbus', m(6, 0x200, 1).hex()[:2], '06')

    # LEDs
    check('LEDs in local mode: programs refused', 'error' in api(op='panel', leds={'u1': 'red'}), True); check('Modbus too', m(6, 0x3010, 1).hex(), '8606')
    api(op='panel', who='web', leds={'u1': 'red', 'u2': 'orange'}); time.sleep(0.1); check('web page sets LEDs', (led('u1'), led('u2'), led('u3')), ('r', 'gr', '-'))
    api(op='config', set={'leds': 'remote'}); check('remote mode: web page refused', 'error' in api(op='panel', who='web', leds={'u1': 'off'}), True)
    check('Modbus sets LEDs', (m(16, 0x3010, 2, data=b'\x04\0\1\0\5').hex()[:2], m.regs(0x3010, 7)), ('10', [1, 5, 0, 0, 0, 0, 0])); seen = set()
    for _ in range(12): time.sleep(0.1); seen.add(led('u2'))
    check('green, and flashing', (led('u1'), seen), ('g', {'g', '-'})); check('wrong colour', (m(6, 0x3010, 8).hex(), 'error' in api(op='panel', leds={'u1': 'pink'}), 'error' in api(op='panel', leds={'u9': 'red'})), ('8603', True, True))
    check('names', api(op='panel', leds={'u7': 'red-blink', 'u2': False})['leds'], {'mode': 'remote', 'u1': 'green', 'u2': 'off', 'u3': 'off', 'u4': 'off', 'u5': 'off', 'u6': 'off', 'u7': 'red-blink'})

    # RUN/STOP switch
    m(6, 0x200, 5); check('remote mode: position is STOP, state is RUN', m.regs(0x3000, 5), [2, 1, 1, 0, 1]); ctl()
    m(6, 0x3001, 0); time.sleep(0.3); check('STOP by Modbus, nothing selected: outputs stay', (m.regs(0x3001, 1), m.regs(0x200, 1), led('run')), ([0], [5], 'r'))
    api(op='config', set={'gate': ['outputs', 'mqtt', 'broker', 'modbus']}); time.sleep(0.4); check('outputs selected: off and locked, but services go on', (m.regs(0x200, 1), m(6, 0x200, 1).hex(), ctl()), ([0], '8606', []))
    check('manual mode refused at STOP', 'STOP' in api(op='manual', id='a', start=1).get('error', ''), True)
    api(op='panel', run=True); time.sleep(0.3); check('RUN by a program', (m.regs(0x3001, 1), m(6, 0x200, 6).hex()[:2], led('run')), ([1], '06', 'g'))
    api(op='config', set={'switch': 'local'}); time.sleep(0.5); s = api(op='status'); check('local: the switch at STOP stops services', (s['panel']['switch']['run'], s['modbus']['listening'], s['panel']['switch']['blocked'], ctl()), (False, False, ['outputs', 'modbus', 'mqtt', 'broker'], ['--no-block stop mosquitto', '--no-block stop pfc200-mqtt']))
    check('still Modbus that may write', s['writer'], 'modbus'); check('flags keep them off', sorted(f for f in os.listdir(f'{T}/panel') if f.startswith('stop')), ['stopped-mosquitto', 'stopped-pfc200-mqtt'])
    check('RUN by a program refused', 'local' in api(op='panel', run=True).get('error', ''), True)
    switch('reset rst'); time.sleep(0.3); s = api(op='status')['panel']['switch']; check('RESET position and RST button change nothing', (s['position'], s['rst'], s['run']), ('reset', True, False))
    switch('run'); time.sleep(0.6); s = api(op='status'); m = M(); check('switch to RUN: all back', (s['panel']['switch']['run'], ctl(), os.listdir(f'{T}/panel'), m(6, 0x200, 1).hex()[:2]), (True, ['--no-block start mosquitto', '--no-block start pfc200-mqtt'], ['remote-run'], '06'))
    api(op='config', set={'gate': [], 'switch': 'remote', 'modbus': False, 'eip': True})

    # EtherNet/IP, with our own scanner
    sys.path.insert(0, f'{K}/usr/lib/python3/dist-packages'); sys.dont_write_bytecode = True; import eip
    async def ethernet_ip():
        n = eip.Scanner('127.0.0.1', 44919); await n.connect(); a = await n.auto()
        check('identity', (a['identity']['product'], a['identity']['name']), (8212, 'PFC200 Full Debian I/O'))
        check('sizes of the assemblies', [a['sizes'][i] for i in range(101, 110)], [6, 2, 4, 16, 4, 13, 15, 3, 12]); check('automatic choice', (a['output'], a['input'], a['output_size'], a['input_size']), (101, 104, 6, 16))
        o = lambda: api(op='status')['image']['out']
        await n.open_io(101, 6, 104, 16, rpi_ms=10); n.output[:] = bytes.fromhex('341278560a05'); await asyncio.sleep(0.5)
        check('outputs arrive', o(), '341278560a05'); check('inputs arrive with status 0', (len(n.input), n.input[0], n.received > 30, n.lost), (16, 0, True, 0)); time.sleep(0); check('LEDs MS and NS', (led('ms'), led('ns')), ('g', 'g'))
        s = api(op='status')['eip']['connections']; check('shown in the status', [(c['kind'], c['output'], c['input']) for c in s], [('owner', 101, 104)])
        x = eip.Scanner('127.0.0.1', 44919); await x.connect()
        async def no(*z, **k):
            try: await x.open_io(*z, **k); await x.close_io(); return 0
            except eip.CipError as e: return e.ext[0] if e.ext else -e.status
        check('second owner refused', await no(102, 2, 105, 4), 0x106); check('wrong sizes', (await no(101, 9, 104, 16), await no(198, 0, 104, 99, heartbeat=True)), (0x127, 0x128)); check('wrong instances', (await no(104, 16, 104, 16), await no(101, 6, 101, 6)), (0x12a, 0x12b)); check('RPI too short', await no(198, 0, 104, 16, rpi_ms=1, heartbeat=True), 0x111)
        check('listen only needs a multicast', await no(199, 0, 104, 16, heartbeat=True), 0x119)
        await x.open_io(198, 0, 107, 15, rpi_ms=20, heartbeat=True); await asyncio.sleep(0.3); check('input only beside the owner', (len(x.input), x.input[12:] != b''), (15, True)); await x.close()
        n.run = False; await asyncio.sleep(0.2); check('scanner in IDLE: outputs off', int(o(), 16), 0); n.run = True; await asyncio.sleep(0.2); check('RUN again', o(), '341278560a05')
        try: await n.message(0x10, eip.path(4, 102, 3), b'\1\0'); e = 0
        except eip.CipError as z: e = z.status
        check('message cannot write beside the owner', e, 0x0c)
        api(op='manual', id='a', start=1); api(op='manual_end', id='a'); await asyncio.sleep(0.2); check('after manual mode the scanner has the outputs again', o(), '341278560a05')
        n.open.cancel(); n.open = None; await asyncio.sleep(0.6); check('scanner silent: outputs off, NS flashes red', (int(o(), 16), api(op='status')['eip']['connections']), (0, [])); n.io.close()
        await n.open_io(102, 2, 105, 4, rpi_ms=20); n.output[:] = b'\xff\xff'; await asyncio.sleep(0.2); check('digital only: 12 outputs, unused bits stay 0', o(), '00000000ff0f'); await n.close_io(); await asyncio.sleep(0.05); check('closed: outputs off', int(o(), 16), 0)
        await n.message(0x10, eip.path(4, 103, 3), b'\1\2\3\4'); check('analog by message', (o(), (await n.get(4, 103, 3)).hex()), ('010203040000', '01020304'))
        for c, i, t, w in ((4, 77, 3, 5), (4, 104, 9, 0x14), (99, 1, 1, 5)):
            try: await n.get(c, i, t); e = 0
            except eip.CipError as z: e = z.status
            check(f'error for {c}/{i}/{t}', e, w)
        api(op='config', set={'writer': 'mqtt'}); await n.open_io(101, 6, 104, 16, rpi_ms=20); n.output[:] = b'\xff' * 6; await asyncio.sleep(0.2); s = api(op='status'); check('somebody else is the writer: refused, inputs still work', (int(s['image']['out'], 16), s['eip']['connections'][0]['refused'], n.received > 3), (0, 'MQTT sets the outputs', True)); await n.close()
        for junk in (b'', b'x' * 30, eip.encap(0x6f, b'\xff' * 40), eip.encap(0x65, b'\1\0\0\0') + b'\x6f\0\xff\xff'):
            r, wr = await asyncio.open_connection('127.0.0.1', 44919); wr.write(junk); wr.close()
        n = eip.Scanner('127.0.0.1', 44919); await n.connect(); check('alive after junk', (await n.identity())['type'], 12); await n.close()
    asyncio.run(ethernet_ip())
    s = api(op='config', set={'eip': False, 'writer': 'auto'}); time.sleep(0.1); check('switched off', (s['eip']['on'], led('ms')), (False, '-'))
finally:
    p.terminate(); print('exit code', p.wait(5))
print(f'{bad} failure(s)'); sys.exit(bool(bad))
