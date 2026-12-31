#!/usr/bin/env python3
"""Tests deleting log entries and sending to a syslog server. Runs as root where systemd-journal-remote and openssl are installed; works on
journals that it makes itself."""
import json, os, shutil, socket, ssl, subprocess, sys, tempfile, threading, time
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); D = tempfile.mkdtemp(dir='/var/tmp'); J = f'{D}/j/m'; os.makedirs(J)
os.environ.update(PFC200_JOURNAL=J, PFC200_ETC=D)
if os.path.isdir(f'{R}/packages'): sys.path.insert(0, f'{R}/packages/pfc200-web/usr/lib/python3/dist-packages')
from pfc200web import forward, journal, system
bad = 0
def check(what, ok, info=''):
    global bad; bad += not ok; print('ok  ' if ok else 'FAIL', what, '' if ok else info, flush=True)

T0 = int(time.time()) - 3 * 86400
def make(first, n, early=0):
    b = b''
    for i in range(first, first + n):
        us = (T0 + i * 60 - early) * 1000000; m = f'entry {i} ' + ('needle (x)' if i % 10 == 0 else 'hay')
        f = {'__REALTIME_TIMESTAMP': us, '__MONOTONIC_TIMESTAMP': i * 1000000, '_BOOT_ID': '0123456789abcdef0123456789abcdef', 'PRIORITY': i % 8, '_SYSTEMD_UNIT': f'unit{i % 3}.service', 'SYSLOG_IDENTIFIER': f'prog{i % 3}', '_PID': 100 + i, '_HOSTNAME': 'plc'}
        b += b''.join(f'{k}={v}\n'.encode() for k, v in f.items())
        m = (m + '\nsecond line\0\xff').encode() if i % 7 == 0 else m.encode()
        b += (b'MESSAGE\n' + len(m).to_bytes(8, 'little') + m + b'\n' if b'\n' in m else b'MESSAGE=' + m + b'\n') + b'\n'
    p = f'{J}/system@{"ab" * 16}-{first:016x}-{first:016x}.journal'; subprocess.run([journal.IMPORT, '-o', p, '-'], input=b, check=True, capture_output=True); os.chmod(p, 0o640); return p
def snapshot(*a): return [json.loads(l) for l in subprocess.run(['journalctl', '-D', J, '-q', '-a', '-o', 'json', '--no-pager', *a], capture_output=True, text=True).stdout.splitlines()]
def num(e): m = e['MESSAGE']; return int((m if isinstance(m, str) else bytes(m).decode(errors='replace')).split()[1])

files = [make(0, 500), make(500, 500), make(1000, 500)]; old = snapshot(); check('1500 entries', len(old) == 1500, len(old))
t = [x['t'] for x in system.logs({'search': 'entry', 'lines': 50})]; check('a search lists the newest 50, in order', len(t) == 50 and t == sorted(t) and t[-1] == max(int(e['__REALTIME_TIMESTAMP']) for e in old) // 1000)
def deletes(what, q, gone):
    global old
    n = journal.count(q); want = [e for e in old if not gone(num(e), e)]; k = journal.clear(q); new = snapshot()
    check(f'{what}: {k} deleted, the others are unchanged', n == k == len(old) - len(want) and k > 0 and new == want, (n, k, len(old), len(want), len(new))); old = new
files.append(make(2000, 200, 86400)); old = snapshot(); print('    a file whose times overlap:', len(old), 'entries')
i1 = os.stat(files[0]).st_ino; deletes('search', {'search': 'needle (x)', 'since': ''}, lambda i, e: i % 10 == 0); s = os.stat(files[0]); check('mode is kept, file is new', s.st_mode & 0o777 == 0o640 and s.st_ino != i1)
deletes('service', {'unit': 'unit1.service'}, lambda i, e: i % 3 == 1); deletes('level', {'priority': '3'}, lambda i, e: i % 8 <= 3)
deletes('all filters together', {'priority': '5', 'unit': 'unit2.service', 'search': 'ENTRY 1'}, lambda i, e: i % 8 <= 5 and i % 3 == 2 and str(i)[0] == '1')
limit = time.time() - 2.5 * 86400
i = [os.stat(f).st_ino for f in files]; check('nothing matches', journal.clear({'search': 'not there'}) == 0 and [os.stat(f).st_ino for f in files] == i)
deletes('since', {'since': '7d', 'search': 'entry 12'}, lambda i, e: str(i).startswith('12'))
for q in ({'unit': 'a b;c'}, {'priority': '9'}):
    try: journal.clear(q); check('wrong filter', False)
    except ValueError: check('wrong filter is refused', True)
real, journal.IMPORT = journal.IMPORT, '/bin/false'
try: journal.clear({'search': 'entry 1'}); check('failure', False)
except ValueError: check('failing import: nothing is lost', snapshot() == old)
journal.IMPORT = real; check('no rests', os.listdir(f'{D}/j') == ['m'], os.listdir(f'{D}/j'))
n = len(old); check('everything', journal.clear({}) == n and not snapshot() and not os.listdir(J))

# --- syslog. The journal here is a directory that nobody appends to, so new entries come from a stand-in for journalctl
E = {'__REALTIME_TIMESTAMP': '1700000000123456', '__CURSOR': 's=1', 'MESSAGE': 'hello\nwörld', 'PRIORITY': '4', 'SYSLOG_FACILITY': '10', 'SYSLOG_IDENTIFIER': 'my prog', '_PID': '42', '_HOSTNAME': 'plc.example'}
check('RFC 5424', forward.line(E, {'format': 'rfc5424', 'transport': 'tcp'}) == '<84>1 2023-11-14T22:13:20.123456Z plc.example my_prog 42 - - hello wörld'.encode(), forward.line(E, {'format': 'rfc5424', 'transport': 'tcp'}))
os.environ['TZ'] = 'UTC'; time.tzset(); check('RFC 3164', forward.line(E, {'format': 'rfc3164', 'transport': 'tcp'}) == '<84>Nov 14 22:13:20 plc my_prog[42]: hello wörld'.encode(), forward.line(E, {'format': 'rfc3164', 'transport': 'tcp'}))
check('long messages are cut', len(forward.line({**E, 'MESSAGE': 'ö' * 9000}, {'format': 'rfc5424', 'transport': 'udp'})) in (2047, 2048)); check('binary message', forward.line({**E, 'MESSAGE': [104, 105, 255]}, {'format': 'rfc5424', 'transport': 'udp'}).endswith('hi\ufffd'.encode()))
os.makedirs(f'{D}/bin'); open(f'{D}/feed', 'w').close()
open(f'{D}/bin/journalctl', 'w').write(f'#!/usr/bin/python3 -u\nimport sys,time\na=sys.argv; f=open("{D}/feed"); c=next((x[15:] for x in a if x.startswith("--after-cursor=")),"")\nif "-f" not in a: L=f.read().splitlines(); print(L[-1] if L else ""); sys.exit()\nseen=not c or c=="s=0"\nwhile 1:\n l=f.readline()\n if not l: time.sleep(0.05); continue\n if seen: print(l,end="",flush=True)\n elif \'"%s"\'%c in l: seen=True\n'); os.chmod(f'{D}/bin/journalctl', 0o755)
def feed(a, b):
    with open(f'{D}/feed', 'a') as f:
        for i in range(a, b): f.write(json.dumps({**E, '__CURSOR': f's={i}', 'MESSAGE': f'number {i}'}) + '\n')
CODE = f"import sys\nfrom pfc200web import forward as f\nf.STATE='{D}/state'; f.PLACE='{D}/place'\nf.Forwarder().run()"
def start(**c): json.dump(c, open(forward.CONFIG, 'w')); return subprocess.Popen([sys.executable, '-c', CODE], env={**os.environ, 'PATH': f'{D}/bin:' + os.environ['PATH'], 'PYTHONPATH': ':'.join(sys.path)})
def end(p): p.terminate(); p.wait(15)
def state(): return json.loads(system.read(f'{D}/state', '{}') or '{}')
def wait(f, t=15):
    e = time.time() + t
    while time.time() < e:
        if f(): return True
        time.sleep(0.05)
    return False
class Tcp:
    def __init__(self, ctx=None): self.b = b''; self.l = socket.create_server(('127.0.0.1', self.port) if hasattr(self, 'port') else ('127.0.0.1', 0)); self.port = self.l.getsockname()[1]; self.ctx = ctx; self.conns = []; threading.Thread(target=self.run, daemon=True).start()
    def run(self):
        while True:
            try: s, _ = self.l.accept()
            except OSError: return
            try: s = self.ctx.wrap_socket(s, server_side=True) if self.ctx else s
            except (OSError, ssl.SSLError): continue
            self.conns.append(s); threading.Thread(target=self.read, args=(s,), daemon=True).start()
    def read(self, s):
        try:
            while b := s.recv(65536): self.b += b
        except OSError: pass
    def close(self):
        self.l.shutdown(socket.SHUT_RDWR); self.l.close()
        for s in self.conns:
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            s.close()
feed(0, 5); u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.bind(('127.0.0.1', 0)); u.settimeout(8); p = start(host='127.0.0.1', port=u.getsockname()[1], transport='udp'); wait(lambda: state().get('connected')); feed(5, 8)
check('UDP: only new entries', [u.recv(4096).split()[-1] for _ in range(3)] == [b'5', b'6', b'7']); end(p); feed(8, 10); p = start(host='127.0.0.1', port=u.getsockname()[1], transport='udp'); check('after a restart it goes on where it was', [u.recv(4096).split()[-1] for _ in range(2)] == [b'8', b'9']); end(p)
t = Tcp(); port = t.port; p = start(host='127.0.0.1', port=port, transport='tcp'); wait(lambda: state().get('connected')); feed(10, 200); check('TCP: one line each', wait(lambda: t.b.count(b'\n') == 190) and [l.split()[-1] for l in t.b.splitlines()] == [b'%d' % i for i in range(10, 200)], t.b[-100:])
t.close(); check('server gone is noticed without traffic', wait(lambda: not state().get('connected') and state().get('error'))); feed(200, 700); time.sleep(3); Tcp.port = port; t = Tcp(); check('server back: nothing is missing', wait(lambda: t.b.count(b'\n') == 500, 40) and t.b.splitlines()[0].endswith(b' 200'), t.b[:100]); end(p); t.close(); del Tcp.port
subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-keyout', f'{D}/k', '-out', forward.CA, '-days', '2', '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost'], check=True, capture_output=True); x = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); x.load_cert_chain(forward.CA, f'{D}/k')
t = Tcp(x); p = start(host='localhost', port=t.port, transport='tls', tls='own'); wait(lambda: state().get('connected')); feed(700, 703); wait(lambda: t.b.endswith(b'702')); r = t.b; msgs = []
while r: n, r = r.split(b' ', 1); msgs.append(r[:int(n)]); r = r[int(n):]
check('TLS with own certificate, counted frames', [m.split()[-1] for m in msgs] == [b'700', b'701', b'702'], t.b[:200]); end(p)
p = start(host='localhost', port=t.port, transport='tls', tls='system'); check('TLS: unknown certificate is refused', wait(lambda: 'sign' in (state().get('error') or '').lower()), state()); end(p)
shutil.rmtree(D); print(bad, 'failure(s)'); sys.exit(bad > 0)
