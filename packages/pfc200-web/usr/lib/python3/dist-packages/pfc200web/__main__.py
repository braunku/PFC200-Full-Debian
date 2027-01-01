"""pfc200-web: settings, status and I/O pages of the controller.

  pfc200-web                 run the server (done by the service)
  pfc200-web --setup-code    show the code for creating the web password
  pfc200-web --set-password  set the web password here"""
import asyncio, base64, contextlib, fcntl, getpass, hashlib, hmac, json, os, pty, pwd, re, secrets, signal, ssl, struct, subprocess, sys, tempfile, termios, time, urllib.parse
from aiohttp import web, WSMsgType
import eip
from . import broker, dataconf, datalayer, eipscan, forward, journal, modbus, mqtt, nodeio, opcua, system

# the variables are for running a second copy beside the real one, for tests
ETC, VAR, RUN = os.environ.get('PFC200_ETC', '/etc/pfc200'), os.environ.get('PFC200_VAR', '/var/lib/pfc200-web'), os.environ.get('PFC200_RUN', '/run/pfc200-web')
AUTH, CONFIG, CODE = f'{ETC}/web-password', f'{ETC}/web.json', f'{RUN}/setup-code'
PENDING, BACKUP_SUM = f'{VAR}/network-pending', '/var/lib/pfc200/internal-flash.sha256'
STATIC = os.path.join(os.path.dirname(__file__), 'static')
PORT = int(os.environ.get('PFC200_WEB_PORT', 80))
SESSION_HOURS, NETWORK_SECONDS, COPY_PHRASE = 12, 120, 'ERASE HOME1 ON 750-8212'
LOGOS = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp', 'svg': 'image/svg+xml'}


# --- password: scrypt hash in a root-only file
def hash_password(p, salt): return hashlib.scrypt(p.encode(), salt=salt, n=1 << 14, r=8, p=1).hex()
def set_password(p):
    if len(p) < 10: raise ValueError('the password needs at least 10 characters')
    if len(p) > 200: raise ValueError('the password is too long')
    salt = secrets.token_bytes(16); old = os.umask(0o077)
    try: system.write(AUTH, f'{salt.hex()}:{hash_password(p, salt)}\n')
    finally: os.umask(old)
def check_password(p):
    salt, _, h = system.read(AUTH).partition(':')
    return bool(h) and len(p) <= 200 and hmac.compare_digest(hash_password(p, bytes.fromhex(salt)), h)

def setup_code():
    """One-time code for the first visit. Shown at the login prompt of the service port, or chosen in pfc200.conf."""
    c = system.read(f'{ETC}/web-setup-code') or system.read(CODE)
    if not c:
        c = '-'.join(''.join(secrets.choice('ABCDEFGHJKMNPQRSTUVWXYZ23456789') for _ in range(4)) for _ in range(2))
        system.write(CODE, c + '\n')
    os.chmod(RUN, 0o700)
    system.write('/run/issue.d/pfc200-web.issue', f'Web page, address on X1: \\4{{ethX1}}  X2: \\4{{ethX2}}  setup code: {c}\n\n')
    return c
def setup_done():
    for f in (CODE, f'{ETC}/web-setup-code', '/run/issue.d/pfc200-web.issue'):
        if os.path.exists(f): os.unlink(f)


def save_ca(path, t):
    try: ssl.create_default_context().load_verify_locations(cadata=str(t))
    except (ssl.SSLError, ValueError): raise ValueError('this is not a certificate in PEM form') from None
    system.write(path, str(t).strip() + '\n')


class Server:
    def __init__(self):
        self.config = {'name': '', 'https': False, 'parts': dict(nodeio.PARTS)}
        try: self.config.update(json.loads(system.read(CONFIG, '{}')))
        except ValueError: pass
        self.sessions, self.failures = {}, {}
        self.sampler, self.tcp, self.rtu_lock = system.Sampler(), modbus.Tcp(), asyncio.Lock()
        self.clearing, self.data_lock = asyncio.Lock(), asyncio.Lock(); self.job = {'state': 'idle', 'lines': []}; self.backup = {'state': 'none'}; self.network_timer = None; self.runners = []

    def save(self): system.write(CONFIG, json.dumps(self.config, indent=1))

    # --- access
    def session(self, r):
        t = r.cookies.get('pfc200'); s = self.sessions.get(t)
        if not s or s < time.monotonic(): self.sessions.pop(t, None); return None
        self.sessions[t] = time.monotonic() + SESSION_HOURS * 3600; return t

    OPEN = {('GET', '/api/session'), ('POST', '/api/setup'), ('POST', '/api/login'), ('GET', '/api/logo'), ('POST', '/api/network/confirm')}

    @web.middleware
    async def guard(self, r, handler):
        try:
            if r.path.startswith('/api/'):
                origin = r.headers.get('Origin')
                if (r.method != 'GET' or r.path in ('/api/shell', '/api/mqtt/client', '/api/eip/scanner')) and (not origin or origin.split('://')[-1] != r.host):
                    raise web.HTTPForbidden(text='wrong origin')
                r['session'] = self.session(r)
                if not r['session'] and (r.method, r.path) not in self.OPEN: return web.json_response({'error': 'login'}, status=401)
            resp = await handler(r)
        except (ValueError, KeyError, TypeError) as e: resp = web.json_response({'error': str(e) or type(e).__name__}, status=400)
        except (OSError, asyncio.TimeoutError, subprocess.TimeoutExpired) as e: resp = web.json_response({'error': getattr(e, 'strerror', None) or str(e) or 'timed out'}, status=502)
        if r.get('ws'): return r['ws']         # already answered, a second answer would garble the connection
        if not resp.prepared:
            h = resp.headers
            h.setdefault('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'")
            h['X-Content-Type-Options'] = 'nosniff'; h['Referrer-Policy'] = 'no-referrer'
            h.setdefault('Cache-Control', 'no-store' if r.path.startswith('/api/') else 'no-cache')
        return resp

    def limit(self, r):
        n, t = self.failures.get(r.remote, (0, 0))
        if n >= 5 and time.monotonic() - t < 60: raise web.HTTPTooManyRequests(text='too many attempts, wait a minute')
        if n >= 5: self.failures.pop(r.remote)
    def failed(self, r, what):
        n = self.failures.get(r.remote, (0, 0))[0] + 1; self.failures[r.remote] = (n, time.monotonic())
        print(f'{what} from {r.remote}', flush=True)
    def login_ok(self, r):
        self.failures.pop(r.remote, None); t = secrets.token_urlsafe(32); self.sessions[t] = time.monotonic() + SESSION_HOURS * 3600
        resp = web.json_response({}); resp.set_cookie('pfc200', t, httponly=True, samesite='Strict', secure=r.secure, path='/'); return resp

    async def get_session(self, r):
        return web.json_response({'state': 'ok' if r['session'] else 'login' if os.path.exists(AUTH) else 'setup', 'name': self.config['name'],
                                  'hostname': system.read('/proc/sys/kernel/hostname'), 'secure': r.secure, 'https': self.config['https'], 'own_logo': bool(self.logo())})
    async def post_setup(self, r):
        self.limit(r); q = await r.json()
        if os.path.exists(AUTH): raise ValueError('a password is already set')
        if not hmac.compare_digest(re.sub(r'[\s-]', '', str(q['code'])).upper().encode(), re.sub(r'[\s-]', '', setup_code()).upper().encode()):
            self.failed(r, 'wrong setup code'); raise ValueError('the setup code is wrong')
        await asyncio.to_thread(set_password, str(q['password'])); setup_done(); print('web password created', flush=True); return self.login_ok(r)
    async def post_login(self, r):
        self.limit(r); q = await r.json(); self.failures[r.remote] = (self.failures.get(r.remote, (0, 0))[0] + 1, time.monotonic())   # counted before the slow check
        if not await asyncio.to_thread(check_password, str(q['password'])): print(f'wrong web password from {r.remote}', flush=True); raise ValueError('wrong password')
        return self.login_ok(r)
    async def post_logout(self, r):
        self.sessions.pop(r['session'], None); resp = web.json_response({}); resp.del_cookie('pfc200'); return resp
    async def post_password(self, r):
        q = await r.json(); self.limit(r)
        if not await asyncio.to_thread(check_password, str(q['old'])): self.failed(r, 'wrong web password'); raise ValueError('the current password is wrong')
        await asyncio.to_thread(set_password, str(q['new'])); self.sessions = {r['session']: self.sessions[r['session']]}; return web.json_response({})

    # --- status
    async def iod(self, **q):
        try:
            rd, wr = await asyncio.wait_for(asyncio.open_unix_connection(nodeio.IOD, limit=1 << 20), 2)
            wr.write(json.dumps(q).encode() + b'\n'); a = json.loads(await asyncio.wait_for(rd.readline(), 5)); wr.close()
        except (OSError, ValueError, asyncio.TimeoutError):
            missing = not all(os.path.exists(f'/var/lib/pfc200-kbus/XE164L{i}.bin') for i in (1, 2, 3))
            if q['op'] == 'status': return {'offline': 'the co-processor files are missing' if missing else 'the I/O service is not running', 'missing': missing, 'running': False, 'modules': []}
            raise ValueError('the I/O service is not running') from None
        if 'error' in a and q['op'] != 'status' and len(a) == 1: raise ValueError(a['error'])
        return a

    async def get_status(self, r):
        io = await self.iod(op='status'); boot = await asyncio.to_thread(system.boot_device); now = self.sampler.now
        d = await asyncio.to_thread(lambda: {**system.info(), 'ports': system.cache(10, system.ports), 'health': system.health(now, io, boot['name'])})
        s = os.statvfs('/')
        d.update(now=now, boot=boot, disks=await asyncio.to_thread(system.cache, 60, system.other_disks), disk={'total': s.f_blocks * s.f_frsize, 'used': (s.f_blocks - s.f_bfree) * s.f_frsize}, serial=modbus.serial_present(),
                 leds=system.cache(1, system.leds), panel=io.get('panel'))
        return web.json_response(d)
    async def get_history(self, r):
        return web.json_response(list(self.sampler.coarse if r.query.get('range') == '24h' else self.sampler.fine))

    # --- I/O modules
    async def get_io(self, r):
        s = await self.iod(op='status'); s['mine'] = bool(s.get('manual')) and s['manual'] == self.manual_id(r); s['manual'] = bool(s.get('manual'))
        if s['running']:
            s['modules'] = nodeio.modules(s)
            for m in s['modules']: m['part'] = self.config['parts'].get(m['key'], '') if m['id'] & 0x8000 else m['key']
            s['leds'] = system.cache(2, system.leds); s['links'] = {l['name'].lower(): l['up'] for l in system.cache(5, system.links)}
        # which picture of the controller fits: four network ports, or a serial port
        s['head'] = '8210' if not modbus.serial_present() and len(system.links()) > 2 else '8212'; s['serial'] = modbus.serial_present()
        return web.json_response(s)
    def manual_id(self, r): return hashlib.sha256((r['session'] + r.headers.get('X-Tab', '')).encode()).hexdigest()[:24]
    async def post_io(self, r):
        q = await r.json() if r.can_read_body else {}; a = r.match_info['action']; me = self.manual_id(r)
        if a == 'manual': return web.json_response(await self.iod(op='manual', id=me, start=bool(q.get('start'))))
        if a == 'manual_end': return web.json_response(await self.iod(op='manual_end', id=me))
        if a == 'write': return web.json_response(await self.iod(op='write', id=me, value=q['value'], **{k: q[k] for k in ('bit', 'word') if k in q}))
        if a == 'panel': return web.json_response(await self.iod(op='panel', who='web', **{k: q[k] for k in ('run', 'leds') if k in q}))
        if a == 'rescan': return web.json_response(await self.iod(op='rescan'))
        if a == 'config': return web.json_response(await self.iod(op='config', set=q))
        raise web.HTTPNotFound()

    async def get_panel(self, r):
        io, (units, _, _), c = await asyncio.gather(self.iod(op='status'), asyncio.to_thread(self.overview_files), asyncio.to_thread(mqtt.load)); n = mqtt.node_name(c)
        mq = {'on': units.get('pfc200-mqtt', (0, False))[1] and c['json'], 'write': c['write'], 'prefix': f"{c['base']}/{n}" if c['base'] else n, 'host': c['host'], 'port': c['port'], 'tls': c['tls'] != 'off'}
        return web.json_response({'mqtt': mq, 'panel': io.get('panel'), 'config': io.get('config'), 'leds': system.cache(0.5, system.leds), 'offline': io.get('offline')})
    async def get_scanner(self, r): return await eipscan.serve(r, lambda: self.sessions.get(r['session'], 0) >= time.monotonic())

    async def post_client(self, r):
        q = await r.json(); pdu = modbus.build(q)
        if q.get('transport') == 'rtu':
            async with self.rtu_lock: tx, rx, answer, t = await asyncio.to_thread(modbus.rtu, q, pdu)
        else: tx, rx, answer, t = await self.tcp.request(q, pdu)
        d = {'tx': tx.hex(' '), 'rx': rx.hex(' '), 'ms': round(t * 1000, 1)}
        try: d.update(modbus.parse(q, answer) if answer else {'broadcast': True})
        except ValueError as e: d['error'] = str(e)
        return web.json_response(d)

    # --- MQTT: connection of the I/O modules to a broker
    def mqtt_status(self):
        c = mqtt.load(); on = system.enabled('pfc200-mqtt'); held = system.held('pfc200-mqtt'); st = {}
        if on and not held:
            try: st = json.loads(system.read(mqtt.STATE, '{}'))
            except ValueError: pass
        return {'on': on, 'held': held, 'state': st, 'config': {**{k: v for k, v in c.items() if k != 'password'}, 'has_password': bool(c['password'])}, 'node': mqtt.node_name(c), 'has_ca': os.path.exists(mqtt.CA)}
    async def get_mqtt(self, r):
        d = await asyncio.to_thread(self.mqtt_status); io = await self.iod(op='status'); d['writer'] = io.get('writer'); d['modules'] = [{'pos': m['pos'], 'type': m['type'], 'ins': len(m['ins']), 'outs': len(m['outs'])} for m in nodeio.modules(io)]
        return web.json_response(d)
    @staticmethod
    def mqtt_config(q):
        c = mqtt.load()
        for k, lo, hi in (('port', 1, 65535), ('interval_ms', 100, 60000), ('loss_s', 2, 3600)):
            if k in q: c[k] = modbus.number(q, k, lo, hi)
        for k, ok in (('tls', ('off', 'system', 'own', 'insecure')), ('analog', ('eng', 'raw')), ('on_loss', ('off', 'hold'))):
            if k in q:
                if q[k] not in ok: raise ValueError(f'{k}: this value is not possible')
                c[k] = q[k]
        for k in ('channels', 'write', 'json', 'sparkplug'):
            if k in q: c[k] = bool(q[k])
        for k in ('host', 'user', 'base', 'node', 'sp_group', 'sp_node', 'sp_host'):
            if k in q: c[k] = str(q[k]).strip()[:200]
        if q.get('password') is not None: c['password'] = str(q['password'])[:200]
        if not c['host'] or any(x.isspace() for x in c['host']): raise ValueError('enter the host name or address of the broker')
        if re.search(r'[+#\s]|^/|/$|//|^\$', c['base']): raise ValueError('the first part of the topics must not contain spaces, + or #, and no / at its ends')
        if re.search(r'[+#/\s]', c['node']): raise ValueError('the node name must not contain spaces, /, + or #')
        if any(re.search(r'[+#/]', c[k]) for k in ('sp_group', 'sp_node', 'sp_host')): raise ValueError('Sparkplug names must not contain /, + or #')
        if c['sparkplug'] and (not c['sp_group'] or c['sp_group'] == 'STATE'): raise ValueError('enter a group for Sparkplug B')
        if not c['json'] and not c['sparkplug']: raise ValueError('choose the normal topics, Sparkplug B or both')
        if q.get('ca'): save_ca(mqtt.CA, q['ca'])
        if c['tls'] == 'own' and not os.path.exists(mqtt.CA): raise ValueError('add the certificate of the broker')
        old = os.umask(0o077)
        try: system.write(mqtt.CONFIG, json.dumps(c, indent=1))
        finally: os.umask(old)
    @staticmethod
    def mqtt_switch(on):
        system.switch('pfc200-mqtt', on, mqtt.STATE, lambda s: s.get('connected') or s.get('error'))
        c = mqtt.load(); s = json.loads(system.read(opcua.STATE, '{}') or '{}')
        if s.get('running') and s.get('prefix') != '/'.join(x for x in (c['base'], mqtt.node_name(c)) if x): system.run('systemctl', 'try-restart', 'pfc200-opcua', timeout=60)      # shares the names
    async def post_mqtt(self, r):
        q = await r.json(); on = (await asyncio.to_thread(self.mqtt_status))['on']
        if q.get('local'):      # one click: account on our own broker
            pw = secrets.token_urlsafe(18); c = broker.config()
            if not c['plain']: raise ValueError('port 1883 of the broker is switched off')
            await asyncio.to_thread(broker.set_user, 'pfc200-io', pw); q = {'on': True, 'host': '127.0.0.1', 'port': 1883, 'tls': 'off', 'user': 'pfc200-io', 'password': pw}
        await asyncio.to_thread(self.mqtt_config, q); on = bool(q.get('on', on))
        await asyncio.to_thread(self.mqtt_switch, on); await self.data(op='reload'); return await self.get_mqtt(r)

    # --- OPC UA
    def opcua_status(self):
        c = opcua.load(); on = system.enabled('pfc200-opcua'); held = system.held('pfc200-opcua'); s = {}; m = mqtt.load()
        if on and not held:
            try: s = json.loads(system.read(opcua.STATE, '{}'))
            except ValueError: pass
        cert = opcua.describe(opcua.CRT) if os.path.exists(opcua.CRT) else None
        if cert: cert['missing'] = [i for i in broker.names()[1] if i not in cert['names']]
        return {'on': on, 'held': held, 'state': s, 'config': {k: v for k, v in c.items() if k != 'users'}, 'users': sorted(c['users']), 'certificate': cert, 'clients': opcua.Clients.list(), 'installed': os.path.exists(opcua.SERVER),
                'prefix': '/'.join(x for x in (m['base'], mqtt.node_name(m)) if x)}
    async def get_opcua(self, r):
        d = await asyncio.to_thread(self.opcua_status); io = await self.iod(op='status'); d['writer'] = io.get('writer'); d['modules'] = [{'pos': m['pos'], 'type': m['type'], 'ins': len(m['ins']), 'outs': len(m['outs'])} for m in nodeio.modules(io)]
        return web.json_response(d)
    async def post_opcua(self, r):
        a = r.match_info['action']; again = True
        if a == 'client_add': await asyncio.to_thread(opcua.Clients.add, await r.read()); return await self.get_opcua(r)      # the raw file
        q = await r.json(); on = await asyncio.to_thread(system.enabled, 'pfc200-opcua')
        if a == 'config':
            await asyncio.to_thread(opcua.configure, q); c = opcua.load(); on = bool(q.get('on', on))
            if on and c['anonymous'] == 'no' and not c['users']: raise ValueError('add a user first, or allow access without a login')
            await self.iod(op='config', set={'opcua': on})
        elif a == 'user': await asyncio.to_thread(opcua.set_user, str(q['name']), str(q['password']))
        elif a == 'user_delete': await asyncio.to_thread(opcua.delete_user, str(q['name']))
        elif a == 'certificate': await asyncio.to_thread(opcua.certificate)
        elif a == 'client_trust': opcua.Clients.trust(str(q['id'])); again = False
        elif a == 'client_forget': opcua.Clients.forget(str(q['id']))        # the restart also ends its open connection
        else: raise web.HTTPNotFound()
        if (again and on) or a == 'config': await asyncio.to_thread(system.switch, 'pfc200-opcua', on, opcua.STATE, lambda s: s.get('running') or s.get('error'))
        return await self.get_opcua(r)
    async def get_opcuacert(self, r):
        if not os.path.exists(opcua.CRT): raise ValueError('there is no certificate yet')
        pem = system.read(opcua.CRT); der = base64.b64decode(''.join(pem.split('-----')[2].split()))
        return web.Response(body=der, content_type='application/pkix-cert', headers={'Content-Disposition': f'attachment; filename="{system.read("/proc/sys/kernel/hostname")}-opcua.der"'})

    # --- data layer: devices, global variables, mappings
    async def data(self, **q):
        """Ask the service. None when it does not run"""
        try:
            rd, wr = await asyncio.wait_for(asyncio.open_unix_connection(datalayer.SOCKET, limit=1 << 22), 2)
            try: wr.write(json.dumps(q).encode() + b'\n'); a = json.loads(await asyncio.wait_for(rd.readline(), 15))
            finally: wr.close()
        except (OSError, ValueError, asyncio.TimeoutError): return None
        if 'error' in a: raise ValueError(a['error'])
        return a
    @staticmethod
    def data_on(): return system.cache(3, Server.data_unit)
    @staticmethod
    def data_unit(): return {'on': system.enabled('pfc200-data'), 'held': system.held('pfc200-data')}
    async def get_data(self, r):
        c = await asyncio.to_thread(dataconf.load); io = await self.iod(op='status'); m = await asyncio.to_thread(mqtt.load)
        return web.json_response({**await asyncio.to_thread(self.data_unit), 'config': c, 'live': await self.data(op='live'), 'writer': io.get('writer'), 'serial': modbus.serial_present(), 'prefix': '/'.join(x for x in (m['base'], mqtt.node_name(m)) if x), 'broker': m['host'],
                                  'modules': [{'pos': m['pos'], 'type': m['type'], 'part': self.config['parts'].get(m['key'], '') if m['id'] & 0x8000 else m['key'], 'digital': bool(m['id'] & 0x8000), 'unit': m['unit'], 'ins': len(m['ins']), 'outs': len(m['outs'])} for m in nodeio.modules(io)]})
    async def get_datalive(self, r): return web.json_response({**await asyncio.to_thread(self.data_on), 'live': await self.data(op='live')})
    async def post_data(self, r):
        q = await r.json(); a = r.match_info['action']
        if a == 'config':
            async with self.data_lock:
                old = await asyncio.to_thread(dataconf.load)
                if q.get('rev') != old['rev']: raise ValueError('the settings were changed in another window; reload this page')
                c = await asyncio.to_thread(dataconf.check, q, old); c['rev'] += 1; await asyncio.to_thread(system.write, dataconf.CONFIG, json.dumps(c, indent=1)); on = (await asyncio.to_thread(self.data_unit))['on']
                await self.data_flag(on, c); await self.data(op='reload')
        elif a == 'service':
            on = bool(q['on']); await self.data_flag(on, await asyncio.to_thread(dataconf.load)); await asyncio.to_thread(self.data_switch, on)
        elif a == 'write':
            if await self.data(op='write', values=q['values']) is None: raise ValueError('the data layer is not running')
            return web.json_response({})
        elif a == 'probe':          # what does this EtherNet/IP device offer?
            s = eip.Scanner(str(q['host']).strip())
            try: await s.connect(); return web.json_response(await s.auto('all', True, bool(q.get('inputs_only'))))
            except eip.CipError as e: raise ValueError(f'the device refused: {e}') from None
            except asyncio.TimeoutError: raise ValueError(f'{s.host} does not answer') from None
            except (OSError, asyncio.IncompleteReadError) as e: raise ValueError(f'no connection to {s.host}: {(getattr(e, "strerror", None) or "closed by the device").lower()}') from None
            finally: await s.close()
        elif a == 'discover': return web.json_response(await eip.discover())
        else: raise web.HTTPNotFound()
        return await self.get_data(r)
    async def data_flag(self, on, c):
        """Tells the I/O service whether the data layer wants to set outputs"""
        try: await self.iod(op='config', set={'data': on and dataconf.writes_outputs(c)})
        except ValueError as e: print('data layer:', e, flush=True)
    @staticmethod
    def data_switch(on):
        system.run('systemctl', '--no-reload', 'enable' if on else 'disable', 'pfc200-data')
        if system.held('pfc200-data'): system.write(f'{system.HELD}/stopped-pfc200-data', 'active' if on else ''); return
        system.run('systemctl', 'reset-failed', 'pfc200-data', check=False); system.run('systemctl', 'restart' if on else 'stop', 'pfc200-data', timeout=60)
        for _ in range(40):
            if not on or os.path.exists(datalayer.SOCKET): break
            time.sleep(0.25)

    # --- picture for the status page
    async def get_overview(self, r):
        """Everything that communicates: [{id, name, side, on, ok, text}]. ok None: on, but nobody is connected"""
        io, live, (units, mq, op) = await asyncio.gather(self.iod(op='status'), self.data(op='live'), asyncio.to_thread(self.overview_files)); c = io.get('config') or {}; l = []; held = io.get('panel', {}).get('switch', {}).get('blocked', []) if io.get('panel') else []
        def add(id, name, page, on, ok, text, gate=None): l.append({'id': id, 'name': name, 'page': page, 'on': bool(on), 'ok': None if gate in held else ok, 'text': 'held back by the RUN/STOP switch' if on and gate in held else text if on else 'off'})
        m, n = io.get('modbus', {}), len(io.get('modbus', {}).get('clients', [])); many = lambda n, w: f'{n} {w}{"" if n == 1 else "s"} connected' if n else f'no {w} connected'
        add('modbus', 'Modbus TCP server', 'server', c.get('modbus'), (True if n else None) if m.get('listening') else False, m.get('error') or many(n, 'client'), 'modbus')
        u = io.get('rtu', {}); recent = u.get('last') and time.time() - u['last'] < 10; add('rtu', 'Modbus RTU server', 'server', c.get('rtu'), (True if recent else None) if u.get('listening') else False, u.get('error') or ('requests arrive' if recent else 'no requests'), 'rtu')
        e = io.get('eip', {}); k = e.get('connections', []); wrong = next((x['refused'] for x in k if x['refused']), None); add('eip', 'EtherNet/IP adapter', 'eip', c.get('eip'), False if not e.get('on') or wrong else True if k else None, e.get('error') or (f'outputs refused: {wrong}' if wrong else many(len(k), 'PLC')), 'eip')
        clients = op.get('clients', 0); clients = len(clients) if isinstance(clients, list) else clients or 0
        add('opcua', 'OPC UA server', 'opcua', units['pfc200-opcua'][0], (True if clients else None) if op.get('running') and units['pfc200-opcua'][1] else False, op.get('error') or many(clients, 'client'), 'opcua')
        add('mqtt', 'MQTT', 'mqtt', units['pfc200-mqtt'][0], bool(mq.get('connected')) and units['pfc200-mqtt'][1], 'connected to the broker' if mq.get('connected') else mq.get('error') or 'not connected', 'mqtt')
        add('broker', 'MQTT broker', 'broker', units['mosquitto'][0] or units['mosquitto'][1], units['mosquitto'][1], 'running' if units['mosquitto'][1] else 'not running', 'broker')
        d = units['pfc200-data']; dl = live or {}; faults = sum(x['ok'] is False for x in dl.get('maps', [])); lost = (dl.get('mqtt') or {}).get('online') is False
        add('data', 'Data layer', 'data', d[0], bool(live) and not faults and not lost, (f'{faults} of {len(dl["maps"])} mappings fail' if faults else 'no MQTT connection' if lost else f'{sum(k.startswith("data/") for k in dl["values"])} variables, {len(dl["maps"])} mappings') if live else 'not running', 'data')
        cfg = await asyncio.to_thread(dataconf.load); devices = []
        for x in cfg['devices']:
            s = dl.get('devices', {}).get(x['name']); on = x['on'] and d[0]; devices.append({'name': x['name'], 'kind': x['kind'], 'at': x.get('host') or f'unit {x["unit"]} on X3', 'page': 'eip' if x['kind'] == 'eip' else 'client', 'on': on, 'ok': None if on and 'data' in held else bool(s and s['ok']), 'variables': len(x['variables']),
                            'text': 'switched off' if not x['on'] else 'the data layer is off' if not d[0] else 'held back by the RUN/STOP switch' if 'data' in held else s['text'] if s else 'not running'})
        mods = nodeio.modules(io)
        return web.json_response({'services': l, 'devices': devices, 'bus': {'ok': bool(io.get('running')), 'text': f'{len(mods)} module{"" if len(mods) == 1 else "s"}' if io.get('running') else io.get('offline') or io.get('error') or 'not running'}, 'writer': io.get('writer'),
                                  'modules': [{'pos': m['pos'], 'type': m['type'], 'ins': len(m['ins']), 'outs': len(m['outs'])} for m in mods], 'head': '8210' if not modbus.serial_present() and len(system.links()) > 2 else '8212'})
    UNITS = ('pfc200-opcua', 'pfc200-mqtt', 'mosquitto', 'pfc200-data')
    @staticmethod
    def overview_files():
        def units(): return {u: (a == 'enabled', b == 'active') for u, a, b in zip(Server.UNITS, system.run('systemctl', 'is-enabled', *Server.UNITS, check=False).split('\n'), system.run('systemctl', 'is-active', *Server.UNITS, check=False).split('\n'))}
        def state(p):
            try: return json.loads(system.read(p, '{}') or '{}')
            except ValueError: return {}
        return system.cache(4, units), state(mqtt.STATE), state(opcua.STATE)

    # --- Mosquitto broker
    async def get_broker(self, r): return web.json_response(await asyncio.to_thread(broker.status))
    async def post_broker(self, r):
        q = await r.json(); a = r.match_info['action']
        if a == 'config': await asyncio.to_thread(broker.apply, q)
        elif a == 'service': await asyncio.to_thread(broker.service, q['action'])
        elif a == 'user': await asyncio.to_thread(broker.set_user, str(q['name']), str(q['password']))
        elif a == 'user_delete': await asyncio.to_thread(broker.delete_user, str(q['name']))
        elif a == 'certificate':
            await asyncio.to_thread(broker.certificate)
            if broker.config()['tls'] and broker.active(): await asyncio.to_thread(broker.restart)
        else: raise web.HTTPNotFound()
        return await self.get_broker(r)
    async def get_brokercert(self, r):
        if not os.path.exists(broker.CRT): raise ValueError('there is no certificate yet')
        return web.Response(text=system.read(broker.CRT) + '\n', content_type='application/x-pem-file', headers={'Content-Disposition': f'attachment; filename="{system.read("/proc/sys/kernel/hostname")}-mqtt.crt"'})

    async def get_mqttclient(self, r):
        """Test client: the browser talks to us by websocket, we talk MQTT."""
        import paho.mqtt.client as paho
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 18); await ws.prepare(r); r['ws'] = ws
        loop = asyncio.get_running_loop(); out = asyncio.Queue(); lost = 0; client = None
        def tell(d):
            nonlocal lost
            if out.qsize() > 500: lost += 1; return
            if lost: d['lost'] = lost; lost = 0
            out.put_nowait(d)
        def later(d): loop.call_soon_threadsafe(tell, d)
        async def sender():
            while True: await ws.send_json(await out.get())
        def message(c, u, m):
            try: text = m.payload[:20000].decode()
            except UnicodeDecodeError: text = 'hex ' + m.payload[:2000].hex(' ')
            later({'t': 'msg', 'topic': m.topic, 'payload': text, 'qos': m.qos, 'retain': m.retain})
        def connected(c, u, f, reason, p):
            later({'t': 'state', 'on': not reason.is_failure, 'text': 'Connected' if not reason.is_failure else f'The broker refused: {reason}'})
            if reason.is_failure: c.disconnect()
        def disconnected(c, u, f, reason, p):       # after a refusal or our own disconnect the text is already there
            if reason.is_failure: later({'t': 'state', 'on': False, 'text': f'Connection lost: {reason}'})
        def close():
            if client: client.disconnect(); client.loop_stop()
        task = asyncio.create_task(sender())
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT or self.sessions.get(r['session'], 0) < time.monotonic(): break
                try:
                    q = json.loads(m.data); op = q['op']
                    if op == 'connect':
                        await asyncio.to_thread(close); client = None
                        host, port = str(q['host']).strip(), modbus.number(q, 'port', 1, 65535); tls = q.get('tls', 'off')
                        if not host: raise ValueError('enter the host name or address of the broker')
                        c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id='pfc200-test-' + secrets.token_hex(4), reconnect_on_failure=False); c.connect_timeout = 5
                        c.on_connect, c.on_message = connected, message; c.on_disconnect = disconnected
                        if q.get('user'): c.username_pw_set(str(q['user']), str(q.get('password') or '') or None)
                        if tls != 'off': c.tls_set_context(mqtt.tls_context(tls, broker.CRT))
                        try: await asyncio.to_thread(c.connect, host, port, 30)
                        except ssl.SSLCertVerificationError as e: raise ValueError(f'the certificate was not accepted: {e.verify_message}') from None
                        except ssl.SSLError as e: raise ValueError(f'no encrypted connection: {e.reason or e}') from None
                        except OSError as e: raise ValueError(f'no connection to {host} port {port}: {(e.strerror or str(e)).lower()}') from None
                        client = c; c.loop_start()
                    elif op == 'disconnect': await asyncio.to_thread(close); client = None; tell({'t': 'state', 'on': False, 'text': 'Disconnected'})
                    elif not client or not client.is_connected(): raise ValueError('connect first')
                    elif op == 'sub': client.subscribe(str(q['topic']), modbus.number(q, 'qos', 0, 2, 0)); tell({'t': 'sub', 'topic': str(q['topic'])})
                    elif op == 'unsub': client.unsubscribe(str(q['topic'])); tell({'t': 'unsub', 'topic': str(q['topic'])})
                    elif op == 'pub': client.publish(str(q['topic']), str(q.get('payload', '')), modbus.number(q, 'qos', 0, 2, 0), bool(q.get('retain'))); tell({'t': 'sent', 'topic': str(q['topic'])})
                except (ValueError, KeyError, TypeError) as e: tell({'t': 'error', 'text': str(e) or 'invalid request'})
        finally: task.cancel(); await asyncio.to_thread(close)
        return ws

    # --- logs
    async def get_logs(self, r): return web.json_response(await asyncio.to_thread(system.logs, dict(r.query)))
    async def get_logset(self, r): return web.json_response(await asyncio.to_thread(system.log_settings))
    async def post_logset(self, r):
        q = await r.json(); await asyncio.to_thread(system.set_log_settings, int(q['days']), int(q['megabytes'])); return await self.get_logset(r)
    async def get_logcount(self, r): return web.json_response({'count': await asyncio.to_thread(journal.count, dict(r.query))})
    async def post_logclear(self, r):
        q = {k: str(v) for k, v in (await r.json()).items()}; system.log_filter(q)
        if self.clearing.locked(): raise ValueError('entries are being deleted already')
        async with self.clearing: n = int(await asyncio.to_thread(system.run, sys.executable, '-I', '-m', 'pfc200web.journal', json.dumps(q), timeout=3600))
        print(f'{n} log entries deleted from the web page by {r.remote}', flush=True); return web.json_response({'deleted': n})

    # --- syslog server
    def syslog_status(self):
        on = system.enabled('pfc200-syslog'); st = {}
        if on:
            try: st = json.loads(system.read(forward.STATE, '{}'))
            except ValueError: pass
        return {'on': on, 'state': st, 'config': forward.load(), 'has_ca': os.path.exists(forward.CA)}
    async def get_syslog(self, r): return web.json_response(await asyncio.to_thread(self.syslog_status))
    @staticmethod
    def syslog_config(q, on):
        c = forward.load()
        if 'port' in q: c['port'] = modbus.number(q, 'port', 1, 65535)
        if 'priority' in q: c['priority'] = modbus.number(q, 'priority', 0, 7)
        for k, ok in (('transport', ('udp', 'tcp', 'tls')), ('tls', ('system', 'own', 'insecure')), ('format', ('rfc5424', 'rfc3164'))):
            if k in q:
                if q[k] not in ok: raise ValueError(f'{k}: this value is not possible')
                c[k] = q[k]
        if 'host' in q: c['host'] = str(q['host']).strip()[:200]
        if on and not c['host'] or re.search(r'[\s/]', c['host']): raise ValueError('enter the host name or address of the syslog server')
        if q.get('ca'): save_ca(forward.CA, q['ca'])
        if c['transport'] == 'tls' and c['tls'] == 'own' and not os.path.exists(forward.CA): raise ValueError('add the certificate of the syslog server')
        system.write(forward.CONFIG, json.dumps(c, indent=1))
    @staticmethod
    def syslog_switch(on):
        if not on or not system.enabled('pfc200-syslog'): system.run('systemctl', 'stop', 'pfc200-syslog', check=False); system.run('systemctl', 'clean', '--what=state', 'pfc200-syslog', check=False)     # starts with the present
        system.switch('pfc200-syslog', on, forward.STATE, lambda s: s.get('connected') or s.get('error'))
    async def post_syslog(self, r):
        q = await r.json(); on = bool(q.get('on', (await asyncio.to_thread(self.syslog_status))['on']))
        await asyncio.to_thread(self.syslog_config, q, on); await asyncio.to_thread(self.syslog_switch, on); return await self.get_syslog(r)
    async def post_syslogtest(self, r):
        p = min(5, forward.load()['priority'])          # a level that is sent
        await asyncio.to_thread(system.run, 'logger', '-t', 'pfc200-web', '-p', 'user.' + ('emerg', 'alert', 'crit', 'err', 'warning', 'notice')[p], 'Test message for the syslog server'); return web.json_response({})

    async def get_logfile(self, r):
        resp = web.StreamResponse(headers={'Content-Type': 'text/plain; charset=utf-8', 'Content-Disposition': f'attachment; filename="{system.read("/proc/sys/kernel/hostname")}-log.txt"'})
        p = await asyncio.create_subprocess_exec('journalctl', '--no-pager', '-o', 'short-iso', stdout=subprocess.PIPE); await resp.prepare(r)
        try:
            while b := await p.stdout.read(65536): await resp.write(b)
        finally:
            if p.returncode is None: p.kill()
            await p.wait()
        return resp

    # --- storage
    async def get_storage(self, r):
        d = await asyncio.to_thread(system.storage); on_card = d['boot']['device'] == 'mmcblk0p2'
        return web.json_response({**d, 'job': self.job, 'backup': self.backup, 'phrase': COPY_PHRASE, 'can_copy': on_card})
    async def get_folders(self, r): return web.json_response(await asyncio.to_thread(system.cache, 300, system.folders))

    async def get_backup(self, r):
        """The whole internal flash as one download. Its checksum is kept and later proves that the copy arrived."""
        if self.backup['state'] == 'running' or self.job['state'] == 'running': raise ValueError('another copy is running')
        if any(l.startswith('/dev/mmcblk1') for l in system.read('/proc/mounts').split('\n')) or system.root_device().startswith('mmcblk1'):
            raise ValueError('the internal flash is in use; start from the SD card for a backup')
        size = int(system.read('/sys/block/mmcblk1/size')) * 512; h = hashlib.sha256(); done = 0
        self.backup = {'state': 'running', 'done': 0, 'size': size}; f = None
        try:
            f = open('/dev/mmcblk1', 'rb', buffering=0)
            resp = web.StreamResponse(headers={'Content-Type': 'application/octet-stream', 'Content-Length': str(size), 'Content-Disposition': f'attachment; filename="{system.read("/proc/sys/kernel/hostname")}-internal-flash.img"'})
            await resp.prepare(r)
            def block(): b = f.read(1 << 20); h.update(b); os.posix_fadvise(f.fileno(), 0, done, os.POSIX_FADV_DONTNEED); return b
            while b := await asyncio.to_thread(block): await resp.write(b); done += len(b); self.backup['done'] = done
            await resp.write_eof()
            if done != size: raise OSError('short read')
            system.write(BACKUP_SUM, h.hexdigest() + '\n'); self.backup = {'state': 'done', 'time': int(time.time())}
            return resp
        finally:
            if f: f.close()
            if self.backup['state'] == 'running': self.backup = {'state': 'failed', 'done': done, 'size': size}

    async def post_copy(self, r):
        q = await r.json()
        if self.job['state'] == 'running' or self.backup['state'] == 'running': raise ValueError('another copy is running')
        if q.get('confirm') != COPY_PHRASE: raise ValueError('the confirmation text does not match')
        proof = str(q.get('proof', ''))
        if not re.search(r'\b[0-9a-fA-F]{64}\b', proof) or len(proof) > 20000: raise ValueError('enter the checksum of your backup')
        self.job = {'state': 'running', 'lines': [], 'started': int(time.time())}; asyncio.create_task(self.copy(proof)); return web.json_response({})
    async def copy(self, proof):
        f = tempfile.NamedTemporaryFile('w', dir=RUN, suffix='.proof'); f.write(proof + '\n'); f.flush(); print('copy to internal flash started', flush=True)
        try:
            p = await asyncio.create_subprocess_exec('pfc200-copy-to-flash', '--backup', f.name, '--confirm', COPY_PHRASE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            async for l in p.stdout: self.job['lines'] = (self.job['lines'] + [l.decode(errors='replace').rstrip()])[-60:]; print('copy:', self.job['lines'][-1], flush=True)
            self.job['state'] = 'done' if await p.wait() == 0 else 'failed'
        except Exception as e: self.job['state'] = 'failed'; self.job['lines'].append(str(e))
        finally: f.close()

    # --- settings
    async def get_settings(self, r):
        d = await asyncio.to_thread(system.settings)
        return web.json_response({**d, 'name': self.config['name'], 'parts': self.config['parts'], 'https': self.config['https'], 'logo': bool(self.logo()), 'serial': modbus.serial_present(),
                                  'pending': os.path.exists(PENDING), 'shell_user': system.shell_user()})
    async def get_timezones(self, r): return web.json_response(await asyncio.to_thread(system.timezones))
    async def post_settings(self, r):
        q = await r.json(); what = r.match_info['what']
        if what == 'general':
            name = str(q['name']).strip()
            if len(name) > 60: raise ValueError('the name is too long')
            if q['hostname'] != system.read('/proc/sys/kernel/hostname'): await asyncio.to_thread(system.set_hostname, str(q['hostname']))
            self.config['name'] = name; self.save()
        elif what == 'parts': self.config['parts'] = {k: str(q.get(k, '')).strip()[:12] for k in nodeio.PARTS}; self.save()
        elif what == 'time': await asyncio.to_thread(system.set_time, str(q['timezone']), bool(q['ntp']), str(q.get('ntp_servers', '')), q.get('now'))
        elif what == 'serial': await asyncio.to_thread(system.set_serial, q['mode'])
        elif what == 'https':
            self.config['https'] = bool(q['on'])
            if q['on']: await asyncio.to_thread(self.certificate)
            self.save(); await self.listen_https()
        else: raise web.HTTPNotFound()
        return await self.get_settings(r)

    async def post_network(self, r):
        """Apply, and go back after two minutes unless a browser reaches the controller and confirms."""
        q = await r.json()
        if os.path.exists(PENDING): raise ValueError('the last change is still waiting for confirmation')
        new = {n: system.network_text(n, q[str(n)]) for n in (1, 2)}; old = {n: system.read(system.netfile(n)) or None for n in (1, 2)}
        change = {n: t for n, t in new.items() if (t or '').strip() != (old[n] or '')}
        if not change: return web.json_response({'changed': False})
        a, b = (re.search(r'^Address=(\S+)', new[n] or '', re.M) for n in (1, 2))
        if a and b:
            import ipaddress
            if ipaddress.ip_interface(a[1]).network.overlaps(ipaddress.ip_interface(b[1]).network): raise ValueError('X1 and X2 must be in different networks')
        token = secrets.token_urlsafe(16); system.write(PENDING, json.dumps({'token': token, 'old': {n: old[n] and old[n] + '\n' for n in change}}))
        async def later():
            await asyncio.sleep(1); await asyncio.to_thread(system.network_apply, change); await asyncio.sleep(NETWORK_SECONDS); await self.network_back()
        self.network_timer = asyncio.create_task(later()); return web.json_response({'changed': True, 'token': token, 'seconds': NETWORK_SECONDS, 'addresses': [m[1].split('/')[0] for n, m in ((1, a), (2, b)) if m and n in change]})
    async def network_back(self):
        if os.path.exists(PENDING):
            print('network change was not confirmed, going back', flush=True)
            old = json.loads(system.read(PENDING))['old']; await asyncio.to_thread(system.network_apply, {int(n): t for n, t in old.items()}); os.unlink(PENDING)
    async def post_confirm(self, r):
        q = await r.json(); p = json.loads(system.read(PENDING, '{}'))
        if not p or not hmac.compare_digest(p['token'], str(q['token'])): raise ValueError('nothing to confirm')
        if self.network_timer: self.network_timer.cancel()
        os.unlink(PENDING); print('network change confirmed', flush=True); return web.json_response({})

    @staticmethod
    def logo(): return next((f'{VAR}/logo.{e}' for e in LOGOS if os.path.exists(f'{VAR}/logo.{e}')), None)
    async def get_logo(self, r):
        f = self.logo() or f'{STATIC}/wago.png'
        # an uploaded SVG is only ever shown as a picture; this keeps it from running scripts if opened directly
        return web.FileResponse(f, headers={'Content-Type': LOGOS[f.rsplit('.', 1)[1]], 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"})
    async def post_logo(self, r):
        b = await r.read()
        if len(b) > 1 << 20: raise ValueError('the picture is larger than 1 MB')
        kind = 'png' if b[:8] == b'\x89PNG\r\n\x1a\n' else 'jpg' if b[:3] == b'\xff\xd8\xff' else 'webp' if b[:4] == b'RIFF' and b[8:12] == b'WEBP' else 'svg' if b'<svg' in b[:2000] else None
        if not kind: raise ValueError('use a PNG, JPEG, WebP or SVG picture')
        self.no_logo(); tmp = f'{VAR}/new'; open(tmp, 'wb').write(b); os.replace(tmp, f'{VAR}/logo.{kind}'); return web.json_response({})
    async def delete_logo(self, r): self.no_logo(); return web.json_response({})
    def no_logo(self):
        while f := self.logo(): os.unlink(f)

    async def post_power(self, r):
        a = (await r.json())['action']
        if a not in ('reboot', 'poweroff'): raise ValueError('unknown action')
        if self.job['state'] == 'running': raise ValueError('the copy to internal flash is running')
        print(f'{a} from the web page', flush=True); asyncio.get_running_loop().call_later(1, lambda: subprocess.Popen(['systemctl', a])); return web.json_response({})

    # --- files in the home directory: files.py does the work with the rights of the normal user
    @staticmethod
    async def files(*a, **q):
        u = pwd.getpwnam(system.shell_user())
        if os.geteuid() == 0: q.update(user=u.pw_uid, group=u.pw_gid, extra_groups=os.getgrouplist(u.pw_name, u.pw_gid))
        return await asyncio.create_subprocess_exec('/usr/bin/python3', '-I', '-S', f'{os.path.dirname(STATIC)}/files.py', a[0], u.pw_dir, *a[1:], stdout=subprocess.PIPE, cwd='/', env={'LC_ALL': 'C.UTF-8', 'PATH': '/usr/bin:/bin'}, limit=1 << 22, **q)
    @staticmethod
    def files_answer(line):
        d = json.loads(line or b'{"error": "the file program has failed"}')
        if 'error' in d: raise ValueError(d['error'])
        return d
    @staticmethod
    async def files_end(p):
        """Also when the browser has gone: without its input the program removes what is incomplete, and ends"""
        if p.stdin: p.stdin.close()
        try: await asyncio.wait_for(asyncio.shield(p.wait()), 10)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            with contextlib.suppress(ProcessLookupError): p.terminate()
            raise
    @staticmethod
    def files_path(r):
        p = r.query.get('path', '')
        if '\0' in p or len(p) > 4000: raise ValueError('this path is not possible')
        return p
    async def get_files(self, r):
        p = await self.files('list', self.files_path(r))
        try: return web.json_response(self.files_answer(await p.stdout.readline()))
        finally: await self.files_end(p)
    async def get_file(self, r):
        path = self.files_path(r); p = await self.files('get', path)
        try:
            size = self.files_answer(await p.stdout.readline())['size']; name = path.split('/')[-1]; plain = re.sub(r'[^A-Za-z0-9 ._()-]', '_', name)
            resp = web.StreamResponse(headers={'Content-Type': 'application/octet-stream', 'Content-Length': str(size), 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store',
                                               'Content-Disposition': f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"})
            await resp.prepare(r); done = 0
            while b := await p.stdout.read(1 << 18): await resp.write(b); done += len(b)
            if done != size: r.transport.close()           # the file became shorter: the browser must not think that it is complete
            else: await resp.write_eof()
            return resp
        finally:
            if p.returncode is None:
                with contextlib.suppress(ProcessLookupError): p.terminate()
            await self.files_end(p)
    async def put_file(self, r):
        size = r.content_length
        if size is None: raise ValueError('the size is missing')
        path = self.files_path(r); p = await self.files('put', path, str(size), 'replace' if r.query.get('replace') else 'new', stdin=subprocess.PIPE)
        async def feed():
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):      # it has refused, the answer says why
                async for b in r.content.iter_chunked(1 << 18): p.stdin.write(b); await p.stdin.drain()
                p.stdin.close()
        answer, body = asyncio.create_task(p.stdout.readline()), asyncio.create_task(feed())
        try:
            await asyncio.wait((answer, body), return_when=asyncio.FIRST_COMPLETED)        # a refusal comes before the whole file is here
            if body.done(): body.result()
            d = self.files_answer(await answer); print(f'{path!r} uploaded from {r.remote}, {size} bytes', flush=True); return web.json_response(d)
        finally:
            body.cancel(); await asyncio.gather(body, return_exceptions=True)
            try: await self.files_end(p)
            finally: answer.cancel()

    # --- shell
    async def get_shell(self, r):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20); await ws.prepare(r); r['ws'] = ws
        user = system.shell_user(); master, slave = pty.openpty(); fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('4H', 24, 80, 0, 0))
        p = subprocess.Popen(['/usr/sbin/runuser', '-l', user], stdin=slave, stdout=slave, stderr=slave, start_new_session=True, env={'TERM': 'xterm-256color', 'PATH': '/usr/bin:/bin'},
                             preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0)); os.close(slave)
        print(f'shell for {user} opened from {r.remote}', flush=True); loop = asyncio.get_running_loop(); queue = asyncio.Queue()
        def readable():
            try: b = os.read(master, 65536)
            except OSError: b = b''
            queue.put_nowait(b)
            if not b or queue.qsize() > 50: loop.remove_reader(master)      # full: go on when the browser has caught up
        loop.add_reader(master, readable)
        async def output():
            while b := await queue.get():
                await ws.send_bytes(b)
                if queue.qsize() == 50: loop.add_reader(master, readable)
            await ws.close()
        out = asyncio.create_task(output())
        try:
            async for m in ws:
                if self.sessions.get(r['session'], 0) < time.monotonic(): break
                if m.type == WSMsgType.BINARY: await asyncio.to_thread(self.write_all, master, m.data)
                elif m.type == WSMsgType.TEXT:
                    q = json.loads(m.data); fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack('4H', min(500, max(2, int(q['rows']))), min(500, max(2, int(q['cols']))), 0, 0))
        except (ValueError, KeyError, OSError): pass
        finally:
            out.cancel(); loop.remove_reader(master); os.close(master)
            try: os.killpg(p.pid, signal.SIGHUP)
            except ProcessLookupError: pass
            await asyncio.to_thread(self.reap, p); print('shell closed', flush=True)
        return ws
    @staticmethod
    def write_all(fd, d):
        while d: d = d[os.write(fd, d):]
    @staticmethod
    def reap(p):
        try: p.wait(5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()

    # --- start
    def certificate(self):
        if os.path.exists(f'{ETC}/web.key'): return
        h = system.read('/proc/sys/kernel/hostname'); old = os.umask(0o077)
        try: system.run('openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '3650', '-subj', f'/CN={h}',
                        '-addext', f'subjectAltName=DNS:{h},DNS:{h}.local', '-keyout', f'{ETC}/web.key', '-out', f'{ETC}/web.crt', timeout=60)
        finally: os.umask(old)
    async def listen_https(self):
        if self.runners: await self.runners.pop().stop()
        if self.config['https']:
            c = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); c.load_cert_chain(f'{ETC}/web.crt', f'{ETC}/web.key')
            s = web.TCPSite(self.runner, None, 443, ssl_context=c, shutdown_timeout=1); await s.start(); self.runners.append(s)

    async def background(self):
        n = 0; await asyncio.sleep(5)
        while True:
            try:
                self.sampler.sample(); n += 1
                if n % 17280 == 60: await asyncio.to_thread(system.clean_logs)
            except Exception as e: print('sampler:', e, flush=True)
            self.sessions = {k: v for k, v in self.sessions.items() if v > time.monotonic()}
            await asyncio.sleep(5)

    async def index(self, r): return web.FileResponse(f'{STATIC}/index.html')

    async def main(self):
        for d in (ETC, VAR, RUN): os.makedirs(d, exist_ok=True)
        os.chmod(VAR, 0o700)
        if not os.path.exists(AUTH): print('no web password yet; setup code:', setup_code(), flush=True)
        await self.network_back()
        app = web.Application(middlewares=[self.guard], client_max_size=2 << 20); a = app.router
        a.add_get('/', self.index); a.add_static('/static/', STATIC)
        for path, fn in {'session': self.get_session, 'status': self.get_status, 'history': self.get_history, 'io': self.get_io, 'logs': self.get_logs, 'logs/settings': self.get_logset, 'logs/count': self.get_logcount, 'logs/syslog': self.get_syslog,
                         'logs/file': self.get_logfile, 'storage': self.get_storage, 'files': self.get_files, 'files/get': self.get_file, 'storage/folders': self.get_folders, 'storage/backup': self.get_backup, 'settings': self.get_settings,
                         'mqtt': self.get_mqtt, 'mqtt/client': self.get_mqttclient, 'panel': self.get_panel, 'eip/scanner': self.get_scanner, 'data': self.get_data, 'data/live': self.get_datalive, 'overview': self.get_overview, 'opcua': self.get_opcua, 'opcua/cert': self.get_opcuacert, 'broker': self.get_broker, 'broker/cert': self.get_brokercert, 'timezones': self.get_timezones, 'logo': self.get_logo, 'shell': self.get_shell}.items(): a.add_get('/api/' + path, fn)
        for path, fn in {'setup': self.post_setup, 'login': self.post_login, 'logout': self.post_logout, 'password': self.post_password, 'io/{action}': self.post_io, 'client': self.post_client,
                         'logs/settings': self.post_logset, 'logs/clear': self.post_logclear, 'logs/syslog': self.post_syslog, 'logs/syslog/test': self.post_syslogtest, 'storage/copy': self.post_copy, 'settings/{what}': self.post_settings, 'network': self.post_network, 'network/confirm': self.post_confirm,
                         'logo': self.post_logo, 'power': self.post_power, 'mqtt': self.post_mqtt, 'opcua/{action}': self.post_opcua, 'data/{action}': self.post_data, 'broker/{action}': self.post_broker}.items(): a.add_post('/api/' + path, fn)
        a.add_delete('/api/logo', self.delete_logo); a.add_put('/api/files', self.put_file)
        self.runner = web.AppRunner(app, access_log=None, handler_cancellation=True); await self.runner.setup(); await web.TCPSite(self.runner, None, PORT, shutdown_timeout=1).start()
        try: await self.listen_https()
        except (OSError, ssl.SSLError) as e: print('https:', e, flush=True)
        print(f'listening on port {PORT}', flush=True); done = asyncio.Event()
        for s in (signal.SIGTERM, signal.SIGINT): asyncio.get_running_loop().add_signal_handler(s, done.set)
        t = asyncio.create_task(self.background()); await done.wait(); t.cancel(); await self.runner.cleanup()


def cli():
    a = sys.argv[1:]
    if a and os.geteuid(): sys.exit('run with sudo')
    if a == ['--setup-code']: print('a web password is already set' if os.path.exists(AUTH) else setup_code())
    elif a == ['--set-password']:
        p = getpass.getpass('New web password: ')
        if p != getpass.getpass('Again: '): sys.exit('the two entries differ')
        try: os.makedirs(ETC, exist_ok=True); set_password(p); setup_done(); print('done')
        except ValueError as e: sys.exit(str(e))
    elif a: sys.exit(__doc__)
    else: asyncio.run(Server().main())

if __name__ == '__main__': cli()
