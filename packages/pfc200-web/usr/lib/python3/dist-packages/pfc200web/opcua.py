"""pfc200-opcua: the I/O modules, the front panel and the state of the controller by OPC UA.

The names are those of the MQTT topics: the node ID of a value is ns=1;s=<base>/<node>/modules/3/outputs/1. The protocol is
done by a separate program (package pfc200-opcua) that runs without rights and asks here before it accepts anything."""
import hashlib, hmac, json, os, queue, re, secrets, shutil, signal, subprocess, sys, tempfile, threading, time
from . import mqtt, nodeio, system
from .nodeio import Refused

ETC = mqtt.ETC
CONFIG, CRT, KEY, PKI, STATE = f'{ETC}/opcua.json', f'{ETC}/opcua.crt', f'{ETC}/opcua.key', f'{ETC}/opcua-clients', os.environ.get('PFC200_OPCUA_STATE', '/run/pfc200-opcua.json')
SERVER = os.environ.get('PFC200_OPCUA_SERVER', '/usr/lib/pfc200-opcua/pfc200-opcua-server')
DEFAULTS = {'port': 4840, 'none': False, 'secure': True, 'anonymous': 'no', 'trust': 'list', 'interval_ms': 250, 'analog': 'eng', 'write': True, 'users': {}}
GOOD, DENIED, STATE_, RANGE, TYPE, CERT = 0, 0x801f0000, 0x80af0000, 0x803c0000, 0x80740000, 0x801a0000

def load():
    c = dict(DEFAULTS)
    try: c.update(json.loads(system.read(CONFIG, '{}')))
    except ValueError: pass
    return c
def save(c):
    old = os.umask(0o077)
    try: system.write(CONFIG, json.dumps(c, indent=1))
    finally: os.umask(old)

def configure(q):
    """Settings from the web page"""
    c = load()
    for k, lo, hi in (('port', 1024, 65535), ('interval_ms', 50, 60000)):
        if k in q:
            if not isinstance(q[k], int) or not lo <= q[k] <= hi: raise ValueError(f'{k} must be {lo} to {hi}')
            c[k] = q[k]
    for k, ok in (('anonymous', ('no', 'read', 'write')), ('trust', ('list', 'all')), ('analog', ('eng', 'raw'))):
        if k in q:
            if q[k] not in ok: raise ValueError(f'{k}: this value is not possible')
            c[k] = q[k]
    for k in ('none', 'secure', 'write'):
        if k in q: c[k] = bool(q[k])
    if not c['none'] and not c['secure']: raise ValueError('switch on at least one of the two: encrypted or not encrypted')
    save(c)
def set_user(name, password):
    if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}', name): raise ValueError('user name: letters, digits and _ . @ - only')
    if not 8 <= len(password) <= 200: raise ValueError('the password needs 8 to 200 characters')
    c = load(); c['users'][name] = hash_password(password); save(c)
def delete_user(name):
    c = load()
    if name not in c['users']: raise ValueError('there is no such user')
    del c['users'][name]; save(c)

# --- users and certificates
def hash_password(p, salt=None):
    salt = salt or secrets.token_hex(16); return salt + ':' + hashlib.pbkdf2_hmac('sha256', p.encode(), bytes.fromhex(salt), 20000).hex()
def check_password(c, user, password):
    h = c['users'].get(user) or hash_password('', '00' * 16)           # the same work for unknown users
    return hmac.compare_digest(hash_password(password, h.split(':')[0]), h) and user in c['users']

def app_uri(): return f"urn:{system.read('/proc/sys/kernel/hostname')}:pfc200-full-debian"
def certificate():
    """Self-signed certificate for the present names and addresses. OPC UA also wants the application URI in it."""
    from . import broker
    dns, ips = broker.names(); t = tempfile.mkdtemp()
    try:
        system.run('openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '3650', '-sha256', '-subj', f'/O=PFC200 Full Debian/CN={dns[0]}', '-addext', 'keyUsage=critical,digitalSignature,nonRepudiation,keyEncipherment,dataEncipherment,keyCertSign',
                   '-addext', 'extendedKeyUsage=serverAuth,clientAuth', '-addext', f'subjectAltName=URI:{app_uri()},' + ','.join([f'DNS:{d}' for d in dns] + [f'IP:{i}' for i in ips]), '-keyout', t + '/k', '-out', t + '/c', timeout=180)
        old = os.umask(0o077)
        try: system.write(KEY, system.read(t + '/k') + '\n')
        finally: os.umask(old)
        system.write(CRT, system.read(t + '/c') + '\n')
    finally: shutil.rmtree(t)

def describe(der_or_path):
    a = ['-in', der_or_path] if isinstance(der_or_path, str) else []; t = subprocess.run(['openssl', 'x509', '-inform', 'DER' if not a or a[1].endswith('.der') else 'PEM', *a, '-noout', '-subject', '-enddate', '-ext', 'subjectAltName', '-nameopt', 'multiline,utf8,-esc_msb'],
                                                                               input=None if a else der_or_path, capture_output=True, timeout=20).stdout.decode('utf-8', 'replace')
    g = lambda p: (re.findall(p, t) or [''])[0].strip()
    return {'name': g(r'commonName\s*= (.*)') or 'no name', 'until': g(r'notAfter=(.*)'), 'uri': g(r'URI:([^,\s]+)'), 'names': re.findall(r'(?:DNS:|IP Address:)([^,\s]+)', t)}

class Clients:
    """Certificates of clients: trusted/ and rejected/, one file each, named after the fingerprint"""
    @staticmethod
    def list():
        r = []
        for state in ('trusted', 'rejected'):
            try: names = sorted(os.listdir(f'{PKI}/{state}'))
            except OSError: continue
            for n in names:
                if n.endswith('.der'): r.append({'id': n[:-4], 'trusted': state == 'trusted', 'fingerprint': ':'.join(re.findall('..', n[:-4].upper())), **describe(f'{PKI}/{state}/{n}')})
        return r
    @staticmethod
    def path(i, state):
        if not re.fullmatch('[0-9a-f]{40}', i): raise ValueError('there is no such certificate')
        return f'{PKI}/{state}/{i}.der'
    @classmethod
    def trust(cls, i):
        a = cls.path(i, 'rejected')
        if not os.path.exists(a): raise ValueError('there is no such certificate')
        os.makedirs(f'{PKI}/trusted', exist_ok=True); os.replace(a, cls.path(i, 'trusted'))
    @classmethod
    def forget(cls, i):
        for s in ('trusted', 'rejected'):
            if os.path.exists(cls.path(i, s)): os.unlink(cls.path(i, s))
    @classmethod
    def add(cls, data):
        """A certificate file, PEM or DER, that somebody uploads"""
        if b'-----BEGIN CERTIFICATE' in data: data = subprocess.run(['openssl', 'x509', '-outform', 'DER'], input=data, capture_output=True, timeout=20).stdout
        if not data or not describe(data)['until']: raise ValueError('this is not a certificate')
        i = hashlib.sha1(data).hexdigest(); cls.forget(i); os.makedirs(f'{PKI}/trusted', exist_ok=True)
        with open(cls.path(i, 'trusted'), 'wb') as f: f.write(data)
    @classmethod
    def known(cls, der):
        """Is this one trusted? If not, keep it, so that it can be trusted by a click"""
        i = hashlib.sha1(der).hexdigest()
        if os.path.exists(cls.path(i, 'trusted')): return open(cls.path(i, 'trusted'), 'rb').read() == der
        d = f'{PKI}/rejected'; os.makedirs(d, exist_ok=True)
        if not os.path.exists(cls.path(i, 'rejected')) and len(os.listdir(d)) < 30:
            with open(cls.path(i, 'rejected'), 'wb') as f: f.write(der)
        return False


class Bridge:
    def __init__(self):
        self.c = load(); m = mqtt.load(); name = mqtt.node_name(m); self.base = m['base']; self.prefix = f"{m['base']}/{name}" if m['base'] else name
        self.node = nodeio.Node('opcua', name, self.c['analog'] == 'eng', self.c['write'], 'OPC UA')
        self.inbox, self.shown, self.folders = queue.Queue(), {}, set(); self.stop = False; self.shape = None
        self.state = {'running': False, 'error': None, 'clients': 0, 'writes': 0, 'refused': 0, 'last_refused': ''}

    def send(self, *f): self.p.stdin.write('\t'.join(re.sub(r'[\t\n\r]', ' ', str(x)) for x in f) + '\n')
    def reader(self):
        for l in self.p.stdout: self.inbox.put(l.rstrip('\n').split('\t'))
        self.inbox.put(['end'])

    # --- the tree. Everything is given as {path: (type, value, writable)}; only differences are sent
    def tree(self):
        n = self.node; s = n.status(); t = {}; w = n.may_write
        for k in ('online', 'io_running', 'writable'): t[f'status/{k}'] = ('b', s[k], 0)
        t['status/reason'] = ('s', s.get('reason', ''), 0)
        p = n.panel()
        if p:
            for k, y in (('position', 's'), ('mode', 's'), ('rst', 'b')): t[f'panel/switch/{k}'] = (y, p['switch'][k], 0)
            t['panel/run'] = ('b', p['switch']['run'], w)
            for k, v in p['leds'].items(): t[f'panel/leds/{k}'] = ('s', v, w and k != 'mode')
        for m, l in zip(n.mods, n.listing()['modules']):
            b = f"modules/{m['pos']}"; v = n.module(m); d = nodeio.digital(m)
            for k in ('type', 'article', 'description', 'unit'): t[f'{b}/{k}'] = ('s', l[k] or '', 0)
            t[f'{b}/id'] = ('u', m['id'], 0)
            for side, xs in (('inputs', m['ins']), ('outputs', m['outs'])):
                for i, x in enumerate(xs): t[f'{b}/{side}/{i + 1}'] = ('b' if d else 'd' if n.real and 'eng' in x else 'u', v[side][str(i + 1)], w and side == 'outputs')
                if not d:
                    for i, x in enumerate(xs): t[f'{b}/raw_{side}/{i + 1}'] = ('u', x['v'], w and side == 'outputs')
            if not d and m['diag']:
                for i, x in enumerate(m['ins']): t[f'{b}/faults/{i + 1}'] = ('s', x.get('diag', ''), 0)
        return t
    def health_tree(self):
        h = self.node.health(); t = {}
        for k, v in h.items():
            if k in ('network', 'checks'): continue
            t[f'health/{k}'] = ('s' if isinstance(v, str) else 'i' if k in ('uptime_s', 'time') else 'd', v if v is not None else 0, 0)
        for k, v in h['network'].items(): t[f'health/network/{k}'] = ('s', ', '.join(v) if v else '', 0)
        for k, v in h['checks'].items(): t[f'health/checks/{k}/state'] = ('s', v['state'], 0); t[f'health/checks/{k}/text'] = ('s', v['text'], 0)
        return t

    def folder(self, path):
        if path in self.folders or not path: return
        up, _, name = path.rpartition('/'); self.folder(up); self.send('O', path, up, name); self.folders.add(path)
    @staticmethod
    def text(y, v): return str(int(v)) if y in 'biu' else repr(float(v)) if y == 'd' else str(v)
    def show(self, t, part=lambda k: True):
        """part: which of the shown values t replaces"""
        shape = lambda x: (x[0], bool(x[2]))
        gone = [k for k in self.shown if part(k) and (k not in t or shape(self.shown[k]) != shape(t[k]))]
        for k in {'/'.join(k.split('/')[:2]) if k.startswith('modules/') else k for k in gone}:          # a module as a whole
            self.send('X', f'{self.prefix}/{k}'); f = f'{self.prefix}/{k}'
            self.folders = {x for x in self.folders if x != f and not x.startswith(f + '/')}
            for x in [x for x in self.shown if x == k or x.startswith(k + '/')]: del self.shown[x]
        for k, x in t.items():
            v = self.text(x[0], x[1])
            if k not in self.shown:
                up, _, name = f'{self.prefix}/{k}'.rpartition('/'); self.folder(up); self.send('V', f'{self.prefix}/{k}', up, name, x[0], int(bool(x[2])), v)
            elif self.shown[k][1] != v: self.send('S', f'{self.prefix}/{k}', v)
            self.shown[k] = (x[0], v, x[2])

    # --- questions
    def write(self, path, text):
        k = path[len(self.prefix) + 1:]; p = k.split('/'); y = self.shown.get(k, ('s',))[0]
        v = text == '1' if y == 'b' else float(text) if y == 'd' else int(text) if y in 'iu' else text
        if p[0] == 'panel': self.node.write_panel({'run': v} if p[1] == 'run' else {'leds': {p[2]: v}})
        else: self.node.write(self.node.items(p[1], {p[2]: {p[3]: v}}))
    def ask(self, kind, f):
        try:
            if kind == 'W':
                self.state['writes'] += 1
                try: self.write(f[0], f[1]); return GOOD
                except (ValueError, OSError) as e:
                    self.state['refused'] += 1; self.state['last_refused'] = f'{f[0]}: {e}'
                    no = self.node.why_not(); return STATE_ if no or isinstance(e, OSError) else RANGE
            if kind == 'L':
                user = bytes.fromhex(f[0]).decode('utf-8', 'replace'); ok = check_password(self.c, user, bytes.fromhex(f[1]).decode('utf-8', 'replace'))
                if not ok: print('wrong user or password', flush=True)
                return GOOD if ok else DENIED
            if kind == 'C':
                der = bytes.fromhex(f[0]); ok = self.c['trust'] == 'all' or Clients.known(der)
                if not ok: print('client certificate not trusted yet:', describe(der)['name'], flush=True)
                return GOOD if ok else CERT
        except (ValueError, IndexError, OSError) as e: print('question failed:', e, flush=True)
        return DENIED

    def note(self):
        with open(STATE + '.new', 'w') as f: json.dump({**self.state, 'prefix': self.prefix, 'time': int(time.time())}, f)
        os.replace(STATE + '.new', STATE)

    def run(self):
        c = self.c; der = lambda *a: subprocess.run(['openssl', *a, '-outform', 'DER'], capture_output=True, check=True, timeout=30).stdout.hex()
        self.note(); s = self.node.poll(lease=5)
        if not os.path.exists(KEY) or describe(CRT)['uri'] != app_uri(): certificate()
        self.p = subprocess.Popen([SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, **({'user': 'nobody', 'group': 'nogroup', 'extra_groups': []} if os.getuid() == 0 else {}))
        threading.Thread(target=self.reader, daemon=True).start()
        for l in (('port', c['port']), ('name', f'PFC200 {self.node.name}'), ('uri', app_uri()), ('cert', der('x509', '-in', CRT)), ('key', der('rsa', '-traditional', '-in', KEY)), ('none', int(c['none'])), ('secure', int(c['secure'])),
                  ('anon', {'no': 0, 'read': 1, 'write': 2}[c['anonymous']]), ('go',)): self.send(*l)
        self.p.stdin.flush(); signal.signal(signal.SIGTERM, lambda *a: setattr(self, 'stop', True)); signal.signal(signal.SIGINT, lambda *a: setattr(self, 'stop', True))
        due = sample = health = note = 0.0
        try:
            while not self.stop:
                now = time.monotonic()
                if now >= sample: self.node.sampler.sample(); sample = now + 5
                if self.state['running'] and now >= due:
                    s = self.node.poll(lease=5); self.show(self.tree(), lambda k: not k.startswith('health/')) if s.get('running') or not self.shown else self.show({**{k: v for k, v in self.tree().items() if not k.startswith('modules/')}}, lambda k: k.startswith(('status/', 'panel/')))
                    if now >= health: self.show(self.health_tree(), lambda k: k.startswith('health/')); health = now + 10
                    self.p.stdin.flush(); due = now + c['interval_ms'] / 1000
                if now >= note: self.note(); note = now + 2
                try: f = self.inbox.get(timeout=max(0.01, min(0.5, due - time.monotonic())))
                except queue.Empty: continue
                if f[0] in 'WLC' and len(f) > 2:
                    r = self.ask(f[0], f[2:]); self.send('R', f[1], f'{r:x}'); self.p.stdin.flush()
                    if f[0] == 'W': due = 0
                elif f[0] == 'ready': self.state['running'] = True; print('ready on port', c['port'], flush=True); note = 0
                elif f[0] == 'clients': self.state['clients'] = int(f[1])
                elif f[0] == 'error': self.state['error'] = f[1]; print('error:', f[1], flush=True)
                elif f[0] == 'log': print(f[1], flush=True)
                elif f[0] == 'end': self.state['error'] = self.state['error'] or 'the server program ended'; break
        except BrokenPipeError: self.state['error'] = 'the server program ended'
        self.state['running'] = False; self.note()
        try: self.node.iod(op='status', source='opcua', lease=0)       # outputs that we set go off
        except OSError: pass
        self.p.terminate(); self.p.wait(10)
        return 0 if self.stop else 1


if __name__ == '__main__': sys.exit(Bridge().run())
