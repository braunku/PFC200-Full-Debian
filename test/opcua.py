#!/usr/bin/env python3
"""Tests the OPC UA server on the PC with simulated modules, with the independent client asyncua (pip install asyncua).
Usage: test/opcua.py SERVER_PROGRAM   (packages/pfc200-opcua/src compiled for the PC)"""
import asyncio, json, logging, os, subprocess, sys, tempfile, time
from asyncua import Client, ua
from asyncua.crypto import security_policies as sp
from asyncua.crypto.cert_gen import setup_self_signed_certificate
from cryptography.x509.oid import ExtendedKeyUsageOID
from pathlib import Path
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); K, W = f'{R}/packages/pfc200-kbus', f'{R}/packages/pfc200-web'
T = tempfile.mkdtemp(); PORT = 14840; URL = f'opc.tcp://127.0.0.1:{PORT}'; bad = 0; logging.disable(logging.CRITICAL)
os.makedirs(f'{T}/etc')
for n in ('run', 'ms', 'ns', *(f'u{i}' for i in range(1, 8))):
    for c in ('green', 'red'): os.makedirs(f'{T}/leds/pca955x:{n}-{c}')
open(f'{T}/switch', 'w').write('run')
os.environ.update(PFC200_ETC=f'{T}/etc', PFC200_IOD_SOCKET=f'{T}/s', PFC200_IOD_CONFIG=f'{T}/io.json', PFC200_SWITCH=f'{T}/switch', PFC200_LEDS=f'{T}/leds', PFC200_PANEL_RUN=f'{T}/panel', PFC200_OPCUA_STATE=f'{T}/state',
                  PFC200_OPCUA_SERVER=os.path.abspath(sys.argv[1]), PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=f'{K}/usr/lib/python3/dist-packages:{W}/usr/lib/python3/dist-packages')
sys.path[:0] = os.environ['PYTHONPATH'].split(':'); sys.dont_write_bytecode = True
from pfc200web import nodeio, opcua
json.dump({'opcua': True}, open(f'{T}/io.json', 'w')); json.dump({'node': 'plc1', 'base': 'pfc200'}, open(f'{T}/etc/mqtt.json', 'w'))
P = 'pfc200/plc1/'; iod = nodeio.Iod(); server = None

def check(name, got, want):
    global bad; ok = got == want; bad += not ok; print('ok  ' if ok else 'FAIL', name, '' if ok else f'got {got!r}, want {want!r}', flush=True)
def start(**c):
    global server; stop(); opcua.save({**opcua.DEFAULTS, 'port': PORT, 'interval_ms': 100, **c}); server = subprocess.Popen([sys.executable, '-m', 'pfc200web.opcua'], stdout=open(f'{T}/log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(100):
        time.sleep(0.1)
        try:
            s = json.load(open(f'{T}/state'))
            if s['running'] or s['error']: return s
        except (OSError, ValueError): pass
def stop():
    global server
    if server: server.terminate(); server.wait(15); server = None
    if os.path.exists(f'{T}/state'): os.unlink(f'{T}/state')
async def refused(x):
    try: await x; return None
    except ua.UaStatusCodeError as e: return ua.StatusCode(e.code).name
    except (ConnectionError, asyncio.TimeoutError) as e: return type(e).__name__
def node(c, p): return c.get_node(ua.NodeId(P + p, 1))
async def put(c, p, v, t): await node(c, p).write_value(v, t)
async def login(user=None, password=None, policy=None, mode=ua.MessageSecurityMode.SignAndEncrypt):
    c = Client(URL, timeout=8); c.application_uri = 'urn:test:client'
    if user: c.set_user(user); c.set_password(password)
    if policy: await c.set_security(policy, certificate=f'{T}/c.der', private_key=f'{T}/c.pem', mode=mode)
    await c.connect(); return c

async def main():
    B, D, U, S = (getattr(ua.VariantType, x) for x in ('Boolean', 'Double', 'UInt16', 'String'))
    await setup_self_signed_certificate(Path(f'{T}/c.pem'), Path(f'{T}/c.der'), 'urn:test:client', 'pc', [ExtendedKeyUsageOID.CLIENT_AUTH], {})
    users = {'anna': opcua.hash_password('secret-pass')}
    check('starts without encryption', start(none=True, secure=False, anonymous='write')['running'], True)
    c = await login(); await asyncio.sleep(1)
    objs = [(await n.read_browse_name()).Name for n in await c.nodes.objects.get_children()]; check('base folder', 'pfc200' in objs, True)
    st = iod(op='status'); mods = nodeio.modules(st); n = nodeio.Node('opcua', 'plc1', True, True, 'OPC UA'); n.poll()
    count = 0
    for m in n.mods:
        v = n.module(m)
        for side in ('inputs', 'outputs'):
            for ch, x in v[side].items():
                if side == 'outputs' or not nodeio.digital(m): continue
                got = await node(c, f"modules/{m['pos']}/{side}/{ch}").read_value(); count += type(got) is bool
    check('digital inputs are Boolean', count, sum(len(m['ins']) for m in n.mods if nodeio.digital(m)))
    check('modules listed', len(await node(c, 'modules').get_children()), len(n.mods))
    do = next(m for m in n.mods if m['type'] == 'DO'); ao = next(m for m in n.mods if m['type'] == 'AO'); q = f"modules/{do['pos']}/outputs/2"
    got = []
    class H:
        def datachange_notification(self, n, v, d): got.append(v)
    sub = await c.create_subscription(100, H()); await sub.subscribe_data_change(node(c, q)); await asyncio.sleep(0.4)
    check('write DO', await refused(put(c, q, True, B)), None); await asyncio.sleep(0.6)
    check('subscription reports it', got, [False, True]); n.poll(); check('set in the process image', n.module(next(m for m in n.mods if m['pos'] == do['pos']))['outputs']['2'], True)
    a = f"modules/{ao['pos']}/outputs/1"; t = (await node(c, a).read_data_value()).Value.VariantType; check('AO in units is Double', t, D)
    check('write AO', await refused(put(c, a, 5.0, D)), None); await asyncio.sleep(0.4); check('AO value', round(await node(c, a).read_value(), 1), 5.0)
    check('AO out of range', await refused(put(c, a, 1e9, D)), 'BadOutOfRange'); check('wrong type', await refused(put(c, q, 1, U)), 'BadTypeMismatch')
    check('input cannot be written', await refused(put(c, 'status/online', False, B)), 'BadNotWritable')
    check('no new nodes by clients', bool(await refused(c.nodes.objects.add_folder(1, 'x'))), True)
    check('LEDs local: refused', await refused(put(c, 'panel/leds/u1', 'red', S)), 'BadOutOfRange')
    iod(op='config', set={'leds': 'remote'}); await asyncio.sleep(0.4)
    check('LED red', await refused(put(c, 'panel/leds/u1', 'red', S)), None); await asyncio.sleep(0.4); check('LED shown', await node(c, 'panel/leds/u1').read_value(), 'red')
    check('STOP', await refused(put(c, 'panel/run', False, B)), None); await asyncio.sleep(0.4); check('run state', await node(c, 'panel/run').read_value(), False)
    iod(op='config', set={'gate': ['outputs']}); await asyncio.sleep(0.4); check('write at STOP', await refused(put(c, q, True, B)), 'BadInvalidState')
    check('RUN again', await refused(put(c, 'panel/run', True, B)), None); iod(op='config', set={'gate': []}); await asyncio.sleep(0.4)
    check('health', await node(c, 'health/state').read_value() in ('good', 'warning', 'critical'), True)
    iod(op='config', set={'modbus': True, 'port': 15503}); await asyncio.sleep(0.5)
    check('Modbus on: refused', await refused(put(c, q, True, B)), 'BadInvalidState'); check('reason', 'Modbus' in await node(c, 'status/reason').read_value(), True)
    iod(op='config', set={'modbus': False}); await asyncio.sleep(0.5); await put(c, q, True, B)
    await c.disconnect(); stop(); check('outputs off after the server ends', any(bytes.fromhex(iod(op='status')['image']['out'])), False)

    check('anonymous read only', start(none=True, secure=False, anonymous='read', users=users)['running'], True); await asyncio.sleep(0.8)
    c = await login(); check('may read', await node(c, 'status/online').read_value(), True); check('may not write', await refused(put(c, q, True, B)), 'BadUserAccessDenied'); await c.disconnect()
    c = await login('anna', 'secret-pass'); check('user may write', await refused(put(c, q, True, B)), None); await c.disconnect()
    check('wrong password', bool(await refused(login('anna', 'nope'))), True); check('unknown user', bool(await refused(login('bob', 'secret-pass'))), True)

    check('encrypted only', start(none=False, secure=True, anonymous='no', users=users)['running'], True); await asyncio.sleep(0.8)
    ends = await Client(URL).connect_and_get_server_endpoints(); check('endpoints', sorted({(e.SecurityPolicyUri.split('#')[1], e.SecurityMode.name) for e in ends}),
        sorted((p, m) for p in ('Basic256Sha256', 'Aes128_Sha256_RsaOaep', 'Aes256_Sha256_RsaPss') for m in ('Sign', 'SignAndEncrypt')))
    check('application URI matches the certificate', {e.Server.ApplicationUri for e in ends}, {opcua.describe(opcua.CRT)['uri']})
    check('without encryption refused', bool(await refused(login('anna', 'secret-pass'))), True)
    check('unknown client refused', bool(await refused(login('anna', 'secret-pass', sp.SecurityPolicyBasic256Sha256))), True)
    l = opcua.Clients.list(); check('and listed', [(x['trusted'], x['name'], x['uri']) for x in l], [(False, 'urn:test:client', 'urn:test:client')]); opcua.Clients.trust(l[0]['id'])
    for p in (sp.SecurityPolicyBasic256Sha256, sp.SecurityPolicyAes128Sha256RsaOaep, sp.SecurityPolicyAes256Sha256RsaPss):
        for m in (ua.MessageSecurityMode.Sign, ua.MessageSecurityMode.SignAndEncrypt):
            async def go():
                c = await login('anna', 'secret-pass', p, m); await asyncio.sleep(0.3); await put(c, q, True, B); await c.disconnect()
            check(f'{p.__name__[14:]} {m.name}', await refused(go()), None)
    check('encrypted, anonymous refused', bool(await refused(login(None, None, sp.SecurityPolicyBasic256Sha256))), True)
    opcua.Clients.forget(l[0]['id']); check('trust withdrawn', bool(await refused(login('anna', 'secret-pass', sp.SecurityPolicyBasic256Sha256))), True)
    check('trust all', start(none=False, secure=True, trust='all', users=users)['running'], True); await asyncio.sleep(0.5)
    async def go(): c = await login('anna', 'secret-pass', sp.SecurityPolicyBasic256Sha256); await c.disconnect()
    check('any client certificate', await refused(go()), None)

p = subprocess.Popen([sys.executable, f'{K}/usr/sbin/pfc200-iod', '--simulate', f'{R}/test/data/modules.json'], stderr=subprocess.DEVNULL)
try: time.sleep(1.5); asyncio.run(main())
finally:
    stop(); p.terminate(); p.wait(5)
    if bad or sys.exc_info()[0]: print(open(f'{T}/log').read()[-3000:])
print(f'{bad} failures'); sys.exit(bool(bad))
