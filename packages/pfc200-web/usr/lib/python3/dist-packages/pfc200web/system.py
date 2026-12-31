"""Reads and changes settings of the Debian system."""
import base64, collections, glob, ipaddress, json, os, re, shutil, ssl, struct, subprocess, time

NETDIR = '/etc/systemd/network'
JOURNALD = '/etc/systemd/journald.conf.d/pfc200-web.conf'
TIMESYNCD = '/etc/systemd/timesyncd.conf.d/pfc200-web.conf'


def run(*cmd, timeout=20, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors='replace')
    if check and r.returncode: raise ValueError((r.stderr or r.stdout).strip() or f'{cmd[0]} failed')
    return r.stdout


def read(path, default=''):
    try:
        with open(path) as f: return f.read().strip('\0\n ')
    except OSError: return default


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'w') as f: f.write(text); f.flush(); os.fsync(f.fileno())
    os.replace(path + '.new', path)


def tls_context(mode, ca):
    """mode: system (public certificate), own (certificate file), insecure (encrypted, but anybody could be the other side)"""
    if mode == 'own': return ssl.create_default_context(cafile=ca)
    x = ssl.create_default_context()
    if mode == 'insecure': x.check_hostname = False; x.verify_mode = ssl.CERT_NONE
    return x


class Cache:
    """Results of slow programs, kept for a few seconds."""
    def __init__(self): self.d = {}
    def __call__(self, seconds, fn, *a):
        k = (fn.__name__, a); t = time.monotonic()
        if k not in self.d or t - self.d[k][0] > seconds: self.d[k] = (t, fn(*a))
        return self.d[k][1]
cache = Cache()


# --- status
class Sampler:
    """CPU, memory and storage in percent: every 5 s for an hour, every minute for a day."""
    def __init__(self):
        self.fine, self.coarse, self.minute = collections.deque(maxlen=720), collections.deque(maxlen=1440), []
        self.last = self.cpu_times(); self.now = [0.0, 0.0, 0.0]
    @staticmethod
    def cpu_times():
        v = [int(x) for x in read('/proc/stat').split('\n')[0].split()[1:9]]; return sum(v), v[3] + v[4]
    def sample(self):
        t = self.cpu_times(); total, idle = t[0] - self.last[0], t[1] - self.last[1]; self.last = t
        m = memory(); d = os.statvfs('/')
        self.now = [round(100 * (1 - idle / total), 1) if total else 0.0, round(100 * m['used'] / m['total'], 1),
                    round(100 * (d.f_blocks - d.f_bfree) / (d.f_blocks - d.f_bfree + d.f_bavail), 1)]
        row = [int(time.time()), *self.now]; self.fine.append(row); self.minute.append(row)
        if len(self.minute) == 12:
            self.coarse.append([row[0]] + [round(sum(r[i] for r in self.minute) / 12, 1) for i in (1, 2, 3)]); self.minute = []


def memory():
    m = {l.split(':')[0]: int(l.split()[1]) * 1024 for l in read('/proc/meminfo').split('\n')}
    return {'total': m['MemTotal'], 'used': m['MemTotal'] - m['MemAvailable']}


def ports():
    """Open (listening) ports with the program behind them; one row per protocol and port."""
    rows = {}
    for line in run('ss', '-Htulnp', check=False).splitlines():
        f = line.split(None, 6)
        if len(f) < 6: continue
        addr, _, port = f[4].rpartition(':'); addr = addr.strip('[]').split('%')[0]
        prog = re.search(r'\(\("([^"]+)"', f[6] if len(f) > 6 else '')
        r = rows.setdefault((f[0], int(port), prog[1] if prog else ''), {'proto': f[0], 'port': int(port), 'program': prog[1] if prog else '', 'local': True})
        if addr != '::1' and not addr.startswith('127.'): r['local'] = False
    return sorted(rows.values(), key=lambda r: (r['local'], r['port'], r['proto']))


# Services that are switched in the web page, and that the RUN/STOP switch may hold back
HELD = os.environ.get('PFC200_PANEL_RUN', '/run/pfc200-panel')
def held(unit): return os.path.exists(f'{HELD}/stopped-{unit}')
def enabled(unit): return run('systemctl', 'is-enabled', unit, check=False).strip() == 'enabled'
def switch(unit, on, state, ready):
    """Start or stop for good. Waits until the state file of the service says that it is ready or why not"""
    run('systemctl', '--no-reload', 'enable' if on else 'disable', unit); run('systemctl', 'stop', unit, timeout=60)
    if held(unit): write(f'{HELD}/stopped-{unit}', 'active' if on else ''); return
    if not on: return
    if os.path.exists(state): os.unlink(state)
    run('systemctl', 'reset-failed', unit, check=False); run('systemctl', 'restart', unit, timeout=60)
    for _ in range(40):
        time.sleep(0.5); s = json.loads(read(state, '{}') or '{}')
        if ready(s): break

def failed_units():
    return [l.split()[0] for l in run('systemctl', 'list-units', '--failed', '--no-legend', '--plain', check=False).splitlines() if l.strip()]


def links():
    r = []
    for n in ('X1', 'X2'):
        d = f'/sys/class/net/eth{n}'
        if os.path.exists(d): r.append({'name': n, 'up': read(d + '/carrier') == '1', 'speed': read(d + '/speed') if read(d + '/carrier') == '1' else '', 'mac': read(d + '/address')})
    for l in r: l['addresses'] = addresses().get('eth' + l['name'], [])
    return r


def leds():
    """LED name -> '', g, r or y. Every read goes over the slow I2C bus, so callers cache this."""
    on = lambda n, c: read(f'/sys/class/leds/pca955x:{n}-{c}/brightness', '0') != '0'
    return {n: ('', 'g', 'r', 'y')[on(n, 'green') + 2 * on(n, 'red')] for n in ('sys', 'run', 'io', 'ms', 'ns', 'u1', 'u2', 'u3', 'u4', 'u5', 'u6', 'u7')}

def addresses():
    return cache(5, _addresses)
def _addresses():
    return {i['ifname']: [f"{a['local']}/{a['prefixlen']}" for a in i.get('addr_info', []) if a['scope'] == 'global']
            for i in json.loads(run('ip', '-j', 'addr', check=False) or '[]')}


def clock():
    # read directly: asking timedatectl starts a service, and that fills the log
    zone = os.path.realpath('/etc/localtime').partition('/zoneinfo/')[2]
    return {'Timezone': zone or 'Etc/UTC', 'NTP': 'yes' if os.path.exists('/etc/systemd/system/sysinit.target.wants/systemd-timesyncd.service') else 'no',
            'NTPSynchronized': 'yes' if os.path.exists('/run/systemd/timesync/synchronized') else 'no'}


def info():
    osr = dict(l.split('=', 1) for l in read('/etc/os-release').split('\n') if '=' in l)
    return {'model': read('/proc/device-tree/model') or 'unknown', 'hostname': read('/proc/sys/kernel/hostname'), 'kernel': os.uname().release,
            'os': f"{osr.get('PRETTY_NAME', '').strip(chr(34))}, {read('/etc/debian_version')}", 'uptime': int(float(read('/proc/uptime').split()[0])),
            'load': os.getloadavg(), 'time': int(time.time()), 'memory': memory(), 'links': links()}


def health(now, io, disk_name):
    """[(name, good|warning|critical, text)]"""
    r = []; level = lambda v, w, c: 'critical' if v >= c else 'warning' if v >= w else 'good'
    r.append(('Processor', level(os.getloadavg()[1], 2, 4), f'{now[0]:.0f} % busy, load {os.getloadavg()[1]:.2f}'))
    r.append(('Memory', level(now[1], 80, 92), f'{now[1]:.0f} % used'))
    r.append((disk_name, level(now[2], 80, 93), f'{now[2]:.0f} % full'))
    ro = any(l.split()[1] == '/' and 'ro' in l.split()[3].split(',') for l in read('/proc/mounts').split('\n'))
    if ro: r.append(('File system', 'critical', 'read-only, the storage may be failing'))
    f = cache(15, failed_units); r.append(('Services', 'warning' if f else 'good', 'failed: ' + ', '.join(f) if f else 'all running'))
    up = [l['name'] for l in links() if l['up']]; r.append(('Network', 'good' if up else 'warning', ' and '.join(up) + ' connected' if up else 'no cable connected'))
    if 'offline' in io: r.append(('I/O modules', 'warning', io['offline']))
    elif io['running']: n = len(io['modules']); r.append(('I/O modules', 'good', f'{n} module{"s" * (n != 1)}, bus running'))
    else: r.append(('I/O modules', 'critical', io['error'] or 'bus stopped'))
    if io.get('modbus', {}).get('error'): r.append(('Modbus server', 'critical', io['modbus']['error']))
    if io.get('eip', {}).get('error'): r.append(('EtherNet/IP', 'critical', io['eip']['error']))
    if 'outputs' in io.get('panel', {}).get('switch', {}).get('blocked', []): r.append(('RUN/STOP', 'warning', 'STOP, outputs are held off'))
    c = cache(30, clock); ok = c.get('NTPSynchronized') == 'yes'
    r.append(('Clock', 'good' if ok or c.get('NTP') == 'no' else 'warning', 'synchronised' if ok else 'set by hand' if c.get('NTP') == 'no' else 'not synchronised yet'))
    return [dict(zip(('name', 'state', 'text'), x)) for x in r]


# --- storage
def root_device():
    n = os.stat('/').st_dev; return os.path.basename(os.path.realpath(f'/dev/block/{os.major(n)}:{os.minor(n)}'))

def boot_device():
    d = root_device()
    return {'device': d, 'name': 'SD card' if d.startswith('mmcblk0') else 'Internal flash' if d.startswith('mmcblk1') else d}

PURPOSE = {'boot': 'Bootloader (never changed)', 'log_backup': 'WAGO log backup', 'settings': 'WAGO settings', 'rootfs.1': 'WAGO system 1 and boot entry',
           'rootfs.2': 'WAGO system 2', 'home1': 'WAGO data 1', 'home2': 'WAGO data 2', 'pfc200-root': 'Debian', 'debian-root': 'Debian', 'PFC200': 'Settings for the first start (pfc200.conf)'}

def usage(dev, mounts):
    """(used, free) of a partition. One that is not mounted stays so: only the ext4 superblock and group table are read."""
    m = [x for x in mounts or [] if x and x[0] == '/']
    if m: s = os.statvfs(m[0]); return (s.f_blocks - s.f_bfree) * s.f_frsize, s.f_bavail * s.f_frsize
    try:
        with open(dev if dev[0] == '/' else '/dev/' + dev, 'rb') as f:
            f.seek(1024); b = f.read(1024)
            if len(b) < 1024 or b[56:58] != b'\x53\xef': return None
            u = lambda o: struct.unpack_from('<I', b, o)[0]; big = u(0x60) & 0x80        # the 64bit feature has more digits
            total = u(4) | (u(0x150) << 32 if big else 0); size = 1024 << u(24); one = struct.unpack_from('<H', b, 0xFE)[0] if big else 32
            groups = -(-(total - u(20)) // u(32)); f.seek((u(20) + 1) * size); t = f.read(groups * one)
        # the total in the superblock is only written when a partition is unmounted, the groups are up to date sooner
        free = sum(struct.unpack_from('<H', t, i * one + 12)[0] | (struct.unpack_from('<H', t, i * one + 0x2C)[0] << 16 if one >= 64 else 0) for i in range(groups))
    except (OSError, struct.error, ZeroDivisionError): return None
    return ((total - free) * size, free * size) if free <= total else None

def storage():
    out = []
    for d in json.loads(run('lsblk', '-J', '-b', '-o', 'NAME,SIZE,FSTYPE,LABEL,PARTTYPE,TYPE,MOUNTPOINTS'))['blockdevices']:
        if d['type'] != 'disk' or not re.fullmatch(r'mmcblk\d', d['name']): continue
        parts = []
        for p in d.get('children', []):
            if p['parttype'] == '0x5': continue
            q = {'name': p['name'], 'size': p['size'], 'fs': p['fstype'], 'label': p['label'], 'purpose': PURPOSE.get(p['label'], ''), 'root': p['name'] == root_device()}
            if u := usage(p['name'], p.get('mountpoints')): q['used'], q['free'] = u
            parts.append(q)
        # the disk we run from: how full Debian is. Any other: everything that is not free, with partitions that cannot be read as full
        root = next((p for p in parts if p['root']), None); free = sum(p.get('free', 0) for p in parts)
        total = {'used': root['used'], 'free': root['free']} if root else {'used': d['size'] - free, 'free': free} if any('free' in p for p in parts) else {}
        s = f"/sys/block/{d['name']}/device/"; life = read(s + 'life_time').split()
        out.append({'name': d['name'], 'size': d['size'], 'title': 'SD card' if d['name'] == 'mmcblk0' else 'Internal flash', 'model': read(s + 'name'), 'parts': parts, 'root': bool(root), **total,
                    'wear': max((int(x, 16) for x in life), default=0) or None, 'spare': {'0x01': 'normal', '0x02': 'warning', '0x03': 'urgent'}.get(read(s + 'pre_eol_info'))})
    return {'boot': boot_device(), 'disks': out}

def other_disks(): return [{'name': d['title'], 'used': d['used'], 'total': d['used'] + d['free']} for d in storage()['disks'] if not d['root'] and 'used' in d]

FOLDERS = {'/usr': 'Programs', '/var/lib': 'Program data and package lists', '/var/cache': 'Package cache', '/var/log': 'Logs', '/home': 'Home folders', '/boot': 'Kernels', '/etc': 'Settings'}

def folders():
    r = [{'path': l.split('\t')[1], 'name': FOLDERS[l.split('\t')[1]], 'bytes': int(l.split('\t')[0]) * 1024}
         for l in run('nice', 'du', '-xsk', *FOLDERS, timeout=180, check=False).splitlines()]
    return sorted(r, key=lambda x: -x['bytes'])


# --- logs
JOURNAL = ['-D', os.environ['PFC200_JOURNAL']] if os.environ.get('PFC200_JOURNAL') else []       # another directory for tests

def log_filter(q):
    cmd = []; p = q.get('priority', '7')
    if p not in tuple('01234567'): raise ValueError('unknown priority')
    if p != '7': cmd += ['-p', p]
    if q.get('unit'):
        if not re.fullmatch(r'[\w@.:\\-]+', q['unit']): raise ValueError('unknown service')
        cmd += ['-u', q['unit']]
    if q.get('since') in ('1h', '24h', '7d'): cmd.append('--since=-' + q['since'])
    if q.get('boot') == '1': cmd.append('-b')
    if q.get('search'): cmd += ['-g', re.escape(q['search'][:200]), '--case-sensitive=no']
    return cmd

def logs(q):
    n = min(max(int(q.get('lines', 200)), 1), 2000)
    cmd = ['journalctl', *JOURNAL, '-o', 'json', '--no-pager', '-n', str(n), '--output-fields=MESSAGE,PRIORITY,SYSLOG_IDENTIFIER,_COMM,_SYSTEMD_UNIT', *log_filter(q)]
    if q.get('after'): cmd.append('--after-cursor=' + q['after'][:300])
    out = []
    for l in run(*cmd, timeout=60, check=False).splitlines():
        try: j = json.loads(l)
        except ValueError: continue
        m = j.get('MESSAGE') or ''
        if isinstance(m, list): m = bytes(m).decode(errors='replace')
        out.append({'t': int(j['__REALTIME_TIMESTAMP']) // 1000, 'p': int(j.get('PRIORITY', 6)), 'who': j.get('SYSLOG_IDENTIFIER') or j.get('_COMM') or '', 'm': m, 'c': j['__CURSOR']})
    return out[::-1] if q.get('search') else out         # journalctl -g with -n gives the newest first

def log_settings():
    t = read(JOURNALD); g = lambda k: re.search(rf'^{k}=(\d+)', t, re.M)
    d, m = g('MaxRetentionSec'), g('SystemMaxUse'); used = re.search(r'take up ([\d.]+\w)', run('journalctl', '--disk-usage', check=False))
    units = run('systemctl', 'list-units', '--type=service', '--all', '--no-legend', '--plain', check=False)
    return {'days': int(d[1]) if d else 0, 'megabytes': int(m[1]) if m else 0, 'used': used[1] if used else '', 'units': sorted(l.split()[0] for l in units.splitlines() if l.strip() and l.split()[1] == 'loaded')}

def set_log_settings(days, megabytes):
    if not 0 <= days <= 3650: raise ValueError('days must be 0 to 3650')
    if megabytes and not 16 <= megabytes <= 2000: raise ValueError('size must be 16 to 2000 MB')
    # a new file every day (or sooner), because only whole files are deleted
    t = '# Written by the web page\n[Journal]\nStorage=persistent\n' + (f'MaxRetentionSec={days}day\nMaxFileSec=1day\n' if days else '') + (f'SystemMaxUse={megabytes}M\n' if megabytes else '')
    write(JOURNALD, t); run('systemctl', 'restart', 'systemd-journald'); clean_logs()

def clean_logs():
    """journald applies the age limit only when it starts a new file, so do it here once a day as well."""
    t = read(JOURNALD); d, m = re.search(r'^MaxRetentionSec=(\d+)', t, re.M), re.search(r'^SystemMaxUse=(\d+)', t, re.M)
    if d or m: run('journalctl', '--rotate', *([f'--vacuum-time={d[1]}d'] if d else []), *([f'--vacuum-size={m[1]}M'] if m else []), check=False, timeout=60)


# --- settings
def netfile(n): return f'{NETDIR}/50-ethX{n}.network'

def network():
    r = []
    for n in (1, 2):
        t = read(netfile(n)); g = lambda k: re.findall(rf'^{k}=(\S+)', t, re.M)
        r.append({'port': n, 'dhcp': not g('Address'), 'address': (g('Address') or [''])[0], 'gateway': (g('Gateway') or [''])[0], 'dns': ' '.join(g('DNS'))})
    return r

def network_text(n, c):
    if c.get('dhcp'): return None
    try: a = ipaddress.IPv4Interface(c.get('address', ''))
    except ValueError: raise ValueError(f'X{n}: enter an address like 192.168.1.17/24') from None
    if '/' not in c['address'] or a.ip in (a.network.network_address, a.network.broadcast_address) and a.network.prefixlen < 31: raise ValueError(f'X{n}: enter a usable address with prefix, like 192.168.1.17/24')
    t = f'[Match]\nName=ethX{n}\n\n[Network]\nAddress={a}\n'
    if c.get('gateway'):
        try: g = ipaddress.IPv4Address(c['gateway'])
        except ValueError: raise ValueError(f'X{n}: gateway is not an IP address') from None
        if g not in a.network or g == a.ip: raise ValueError(f'X{n}: the gateway must be another address in {a.network}')
        t += f'Gateway={g}\n'
    for d in c.get('dns', '').replace(',', ' ').split():
        try: t += f'DNS={ipaddress.ip_address(d)}\n'
        except ValueError: raise ValueError(f'X{n}: DNS server {d} is not an IP address') from None
    return t + '\n[Link]\nRequiredForOnline=no\n'

def network_apply(files):
    """files: {port: text, or None for DHCP}"""
    for n, t in files.items():
        if t is None:
            if os.path.exists(netfile(n)): os.unlink(netfile(n))
        else: write(netfile(n), t); os.chmod(netfile(n), 0o644)
    run('networkctl', 'reload')
    for n in files: run('networkctl', 'reconfigure', f'ethX{n}', check=False)

def settings():
    c = clock(); t = read(TIMESYNCD); s = re.search(r'^NTP=(.*)', t, re.M)
    return {'hostname': read('/proc/sys/kernel/hostname'), 'timezone': c.get('Timezone', ''), 'ntp': c.get('NTP') == 'yes', 'ntp_servers': s[1] if s else '', 'network': network(),
            'serial_mode': (re.findall(r'^MODE=(\w+)', read('/etc/default/pfc200-serial'), re.M) or ['rs232'])[0]}

def timezones(): return run('timedatectl', 'list-timezones').split()

def set_hostname(h):
    if not re.fullmatch(r'[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', h): raise ValueError('a name may contain letters, digits and hyphens')
    run('hostnamectl', 'set-hostname', h)
    t = read('/etc/hosts') + '\n'; line = f'127.0.1.1\t{h}\n'
    write('/etc/hosts', re.sub(r'^127\.0\.1\.1.*\n', line, t, flags=re.M) if re.search(r'^127\.0\.1\.1', t, re.M) else t + line); os.chmod('/etc/hosts', 0o644)

def set_time(zone, ntp, servers, now=None):
    if zone not in timezones(): raise ValueError('unknown time zone')
    servers = servers.replace(',', ' ').split()
    if any(not re.fullmatch(r'[A-Za-z0-9.:-]+', s) for s in servers): raise ValueError('time servers: names or IP addresses')
    run('timedatectl', 'set-timezone', zone)
    if servers: write(TIMESYNCD, f'[Time]\nNTP={" ".join(servers)}\n'); os.chmod(TIMESYNCD, 0o644)
    elif os.path.exists(TIMESYNCD): os.unlink(TIMESYNCD)
    run('timedatectl', 'set-ntp', 'true' if ntp else 'false')
    if ntp: run('systemctl', 'restart', 'systemd-timesyncd')
    elif now: time.sleep(0.5); run('timedatectl', 'set-time', f'@{int(now)}'); run('hwclock', '-w', check=False)
    cache.d.clear()

def set_serial(mode):
    if mode not in ('rs232', 'rs485'): raise ValueError('unknown mode')
    run('pfc200-serial-mode', mode); f = '/etc/default/pfc200-serial'
    write(f, re.sub(r'^MODE=.*', f'MODE={mode}', read(f, 'MODE=rs232'), flags=re.M) + '\n'); os.chmod(f, 0o644)

def shell_user():
    import pwd
    return next((u.pw_name for u in pwd.getpwall() if 1000 <= u.pw_uid < 60000), 'root')
