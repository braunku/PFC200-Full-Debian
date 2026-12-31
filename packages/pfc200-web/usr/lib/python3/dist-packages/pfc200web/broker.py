"""Settings of the Mosquitto broker on this controller."""
import base64, hashlib, json, os, pwd, re, secrets
from . import system

DIR = '/etc/mosquitto'
CONF, USERS, CRT, KEY, STORE = f'{DIR}/conf.d/pfc200.conf', f'{DIR}/pfc200.passwd', f'{DIR}/pfc200.crt', f'{DIR}/pfc200.key', '/etc/pfc200/broker.json'
DEFAULTS = {'anonymous': False, 'plain': True, 'plain_local': False, 'tls': False}

def config():
    c = dict(DEFAULTS)
    try: c.update(json.loads(system.read(STORE, '{}')))
    except ValueError: pass
    return c

def private(path, text):
    """Readable by root and the broker only."""
    old = os.umask(0o077)
    try: system.write(path, text)
    finally: os.umask(old)
    u = pwd.getpwnam('mosquitto'); os.chown(path, u.pw_uid, u.pw_gid)      # Mosquitto wants to be the owner

def users(): return dict(l.split(':', 1) for l in system.read(USERS).split('\n') if ':' in l)

def set_user(name, password):
    if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}', name): raise ValueError('user name: letters, digits and _ . @ - only')
    if not 8 <= len(password) <= 200: raise ValueError('the password needs 8 to 200 characters')
    # same format as mosquitto_passwd; done here so that the password never shows up in the process list
    salt = secrets.token_bytes(12); h = hashlib.pbkdf2_hmac('sha512', password.encode(), salt, 101, 64); b = lambda x: base64.b64encode(x).decode()
    save_users({**users(), name: f'$7$101${b(salt)}${b(h)}'})

def delete_user(name):
    u = users()
    if name not in u: raise ValueError('there is no such user')
    del u[name]; save_users(u)

def save_users(u):
    private(USERS, ''.join(f'{k}:{v}\n' for k, v in sorted(u.items())))
    if active(): system.run('systemctl', 'reload', 'mosquitto')

def active(): return system.run('systemctl', 'is-active', 'mosquitto', check=False).strip() == 'active'

def names():
    h = system.read('/proc/sys/kernel/hostname'); return [h, f'{h}.local', 'localhost'], ['127.0.0.1'] + [a.split('/')[0] for v in system._addresses().values() for a in v if ':' not in a]

def certificate():
    """New self-signed certificate for the present names and addresses."""
    dns, ips = names(); t = f'{DIR}/.new'
    old = os.umask(0o077)
    try: system.run('openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '3650', '-subj', f'/CN={dns[0]}',
                    '-addext', 'subjectAltName=' + ','.join([f'DNS:{d}' for d in dns] + [f'IP:{i}' for i in ips]), '-keyout', t + '.key', '-out', t + '.crt', timeout=60)
    finally: os.umask(old)
    private(KEY, system.read(t + '.key') + '\n'); private(CRT, system.read(t + '.crt') + '\n'); os.unlink(t + '.key'); os.unlink(t + '.crt')

def cert_info():
    if not os.path.exists(CRT): return None
    t = system.run('openssl', 'x509', '-in', CRT, '-noout', '-enddate', '-ext', 'subjectAltName', '-fingerprint', '-sha256', check=False)
    g = lambda p: (re.findall(p, t) or [''])[0]; ips = re.findall(r'IP Address:([\d.]+)', t)
    return {'until': g(r'notAfter=(.*)'), 'names': re.findall(r'DNS:([^,\s]+)', t) + ips, 'fingerprint': g(r'Fingerprint=(.*)'), 'missing': [i for i in names()[1] if i not in ips]}

def write_conf(c):
    t = '# Written by the web page of the controller. Changes made here are lost.\nper_listener_settings false\nlog_dest syslog\n'
    t += f"allow_anonymous {'true' if c['anonymous'] else 'false'}\n"
    if not os.path.exists(USERS): private(USERS, '')
    t += f'password_file {USERS}\n'
    if c['plain']: t += '\nlistener 1883' + (' 127.0.0.1' if c['plain_local'] else '') + '\n'
    if c['tls']: t += f'\nlistener 8883\ncertfile {CRT}\nkeyfile {KEY}\ntls_version tlsv1.2\n'
    system.write(CONF, t); os.chmod(CONF, 0o644)

def apply(new):
    c = {**config(), **{k: bool(new[k]) for k in DEFAULTS if k in new}}
    if not c['plain'] and not c['tls']: raise ValueError('switch on at least one of the two ports')
    if c['tls'] and not os.path.exists(KEY): certificate()
    old = system.read(CONF); run = active(); write_conf(c)
    if run:
        try: restart()
        except ValueError:
            if old: system.write(CONF, old + '\n'); os.chmod(CONF, 0o644); system.run('systemctl', 'restart', 'mosquitto', check=False)
            raise
    system.write(STORE, json.dumps(c))

def restart():
    system.run('systemctl', 'reset-failed', 'mosquitto', check=False)
    system.run('systemctl', 'restart', 'mosquitto', check=False, timeout=60)
    if not active(): raise ValueError('the broker did not start: ' + ' '.join(system.run('journalctl', '-u', 'mosquitto', '-n', '4', '-o', 'cat', '--no-pager', check=False).split('\n'))[:300])

def service(action):
    if action == 'start':
        if system.held('mosquitto'): raise ValueError('the RUN/STOP switch is at STOP and holds the broker back')
        if not os.path.exists(CONF): write_conf(config())
        restart()
    elif action == 'stop': system.run('systemctl', 'stop', 'mosquitto', timeout=60)
    elif action in ('enable', 'disable'): system.run('systemctl', '--no-reload', action, 'mosquitto', timeout=60)
    else: raise ValueError('unknown action')

def status():
    conn = system.run('ss', '-Htn', 'state', 'established', '( sport = :1883 or sport = :8883 )', check=False)
    return {'active': active(), 'held': system.held('mosquitto'), 'enabled': system.run('systemctl', 'is-enabled', 'mosquitto', check=False).strip() == 'enabled', 'config': config(), 'users': sorted(users()), 'certificate': cert_info(),
            'connections': len([l for l in conn.splitlines() if l.strip()]), 'installed': os.path.exists('/usr/sbin/mosquitto')}
