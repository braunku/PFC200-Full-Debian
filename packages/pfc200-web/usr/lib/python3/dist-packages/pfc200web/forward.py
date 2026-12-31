"""pfc200-syslog: sends the journal to a syslog server by UDP, TCP or TLS.

It follows the journal and remembers its place, so nothing is skipped while the server or the network is away. Runs without root."""
import json, os, re, select, signal, socket, subprocess, sys, time
from . import system

ETC = os.environ.get('PFC200_ETC', '/etc/pfc200')
CONFIG, CA = f'{ETC}/syslog.json', f'{ETC}/syslog-ca.pem'
STATE, PLACE = '/run/pfc200-syslog/state.json', '/var/lib/pfc200-syslog/cursor'
DEFAULTS = {'host': '', 'port': 514, 'transport': 'udp', 'tls': 'system', 'format': 'rfc5424', 'priority': 6}
FIELDS = 'MESSAGE,PRIORITY,SYSLOG_FACILITY,SYSLOG_IDENTIFIER,_COMM,_PID,SYSLOG_PID,_HOSTNAME'

def load():
    c = dict(DEFAULTS)
    try: c.update(json.loads(system.read(CONFIG, '{}')))
    except ValueError: pass
    return c

def word(v, n): return re.sub(r'[^!-~]', '_', str(v or ''))[:n] or '-'

def line(j, c):
    """One journal entry as syslog message, without framing"""
    m = j.get('MESSAGE') or ''
    if isinstance(m, list): m = bytes(x for x in m if isinstance(x, int)).decode(errors='replace')
    m = re.sub(r'[\r\n\0]+', ' ', str(m)).strip()
    num = lambda k, d, hi: int(j[k]) if str(j.get(k, '')).isdigit() and int(j[k]) <= hi else d
    pri = num('SYSLOG_FACILITY', 3, 23) * 8 + num('PRIORITY', 6, 7); us = int(j['__REALTIME_TIMESTAMP']); host = word(j.get('_HOSTNAME') or socket.gethostname(), 255)
    app, pid = j.get('SYSLOG_IDENTIFIER') or j.get('_COMM'), j.get('_PID') or j.get('SYSLOG_PID')
    if c['format'] == 'rfc3164':
        t = time.localtime(us // 1000000); day = f'{t.tm_mday:2d}'; mon = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[t.tm_mon - 1]
        s = f"<{pri}>{mon} {day} {time.strftime('%H:%M:%S', t)} {host.split('.')[0]} {word(app, 32)}{f'[{word(pid, 20)}]' if pid else ''}: {m}"
    else: s = f"<{pri}>1 {time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(us // 1000000))}.{us % 1000000:06d}Z {host} {word(app, 48)} {word(pid, 128)} - - {m}"
    return s.encode()[:2048 if c['transport'] == 'udp' else 8192].decode(errors='ignore').encode()


class Sender:
    def __init__(self, c): self.c, self.s = c, None
    def connect(self):
        c = self.c
        if c['transport'] == 'udp':
            fam, _, _, _, addr = socket.getaddrinfo(c['host'], c['port'], type=socket.SOCK_DGRAM)[0]; s = socket.socket(fam, socket.SOCK_DGRAM); s.connect(addr)
        else:
            s = socket.create_connection((c['host'], c['port']), 10); s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            for k, v in ((socket.TCP_KEEPIDLE, 30), (socket.TCP_KEEPINTVL, 10), (socket.TCP_KEEPCNT, 3), (socket.TCP_USER_TIMEOUT, 20000)): s.setsockopt(socket.IPPROTO_TCP, k, v)
            if c['transport'] == 'tls':
                try: s = system.tls_context(c['tls'], CA).wrap_socket(s, server_hostname=c['host'])
                except BaseException: s.close(); raise
            s.settimeout(20)
        self.s = s
    def check(self):
        """Notice that the server has closed the connection"""
        if self.s and self.c['transport'] != 'udp' and select.select([self.s], [], [], 0)[0]:
            self.s.settimeout(0)
            try:
                if not self.s.recv(4096): raise ConnectionError('the server closed the connection')
            except (BlockingIOError, InterruptedError): pass
            except OSError as e:
                if 'WANT_READ' not in str(e) and 'did not complete' not in str(e): raise
            self.s.settimeout(20)
    def send(self, b):
        if self.s is None: self.connect()
        self.check(); t = self.c['transport']; self.s.sendall(b if t == 'udp' else b + b'\n' if t == 'tcp' else b'%d %s' % (len(b), b))
    def close(self):
        if self.s:
            try: self.s.close()
            except OSError: pass
        self.s = None


class Forwarder:
    def __init__(self):
        self.c = load(); self.out = Sender(self.c); self.stop = False; self.sent = 0; self.error = None; self.ok = False; self.place = system.read(PLACE); self.saved = time.monotonic(); self.noted = 0
        self.last = None
    def note(self, force=False):
        if not force and time.monotonic() - self.noted < 2: return
        self.noted = time.monotonic(); system.write(STATE, json.dumps({'connected': self.ok, 'error': self.error, 'sent': self.sent, 'last': self.last}))
    def save(self):
        if self.place: system.write(PLACE, self.place)
        self.saved = time.monotonic()
    def failed(self, e):
        e = getattr(e, 'verify_message', None) or getattr(e, 'strerror', None) or str(e) or type(e).__name__
        if e != self.error: print(f"syslog server {self.c['host']}: {e}", flush=True)
        self.out.close(); self.ok, self.error = False, e; self.note(True)
    def good(self):
        if not self.ok: print(f"sending to syslog server {self.c['host']}", flush=True)
        self.ok, self.error = True, None
    def deliver(self, b):
        """Try until it works; the journal waits"""
        wait = 1
        while not self.stop:
            try: self.out.send(b); self.good(); return True
            except (OSError, ValueError) as e: self.failed(e)
            t = time.monotonic() + wait; wait = min(30, wait * 2)
            while not self.stop and time.monotonic() < t: time.sleep(0.2)
        return False
    def run(self):
        for s in (signal.SIGTERM, signal.SIGINT): signal.signal(s, lambda *a: setattr(self, 'stop', True))
        if not self.c['host']: sys.exit('no syslog server is set')
        if not self.place:          # switched on just now: start with the present, not with old entries
            t = subprocess.run(['journalctl', '-q', '-n', '1', '-o', 'json', '--output-fields=PRIORITY'], capture_output=True, text=True).stdout; self.place = json.loads(t)['__CURSOR'] if t.strip() else ''; self.save()
        try: self.out.connect(); self.good()
        except (OSError, ValueError) as e: self.failed(e)
        self.note(True); again = 0
        p = subprocess.Popen(['journalctl', '-q', '-f', '--no-tail', '-o', 'json', '--output-fields=' + FIELDS, '-p', str(self.c['priority']), *(['--after-cursor=' + self.place] if self.place else [])], stdout=subprocess.PIPE, bufsize=0)
        rest = b''
        while not self.stop:
            if select.select([p.stdout], [], [], 1)[0]:
                b = os.read(p.stdout.fileno(), 65536)
                if not b: print('journalctl ended', flush=True); break
                *full, rest = (rest + b).split(b'\n')
                for l in full:
                    try: j = json.loads(l); m = line(j, self.c)
                    except (ValueError, KeyError, TypeError): continue
                    if not self.deliver(m): break
                    self.place = j['__CURSOR']; self.sent += 1; self.last = int(time.time()); self.note()
            elif self.out.s:
                try: self.out.check()
                except OSError as e: self.failed(e); again = 0
            elif time.monotonic() > again:                    # nothing to send: still show whether the server is there
                again = time.monotonic() + 30
                try: self.out.connect(); self.good(); self.note(True)
                except (OSError, ValueError) as e: self.failed(e)
            self.note()
            if time.monotonic() - self.saved > 300: self.save()
        p.kill(); p.wait(); self.save(); self.out.close()


if __name__ == '__main__': Forwarder().run()
