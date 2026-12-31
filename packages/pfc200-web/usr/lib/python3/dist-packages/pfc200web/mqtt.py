"""pfc200-mqtt: publishes the I/O modules and the state of the controller by MQTT and accepts writes.

Topics, below <base>/<node>/ (docs/MQTT.md has the complete description):
  status  health  modules  io  modules/<n>  modules/<n>/inputs/<ch>  modules/<n>/outputs/<ch>
  io/set  modules/<n>/set  modules/<n>/outputs/<ch>/set  get            written by others
  reply                                                                  answer to each of these"""
import json, math, os, queue, signal, ssl, sys, time
import paho.mqtt.client as paho
from . import nodeio, system

ETC = os.environ.get('PFC200_ETC', '/etc/pfc200')
CONFIG, CA, STATE = f'{ETC}/mqtt.json', f'{ETC}/mqtt-ca.pem', os.environ.get('PFC200_MQTT_STATE', '/run/pfc200-mqtt.json')
DEFAULTS = {'host': '127.0.0.1', 'port': 1883, 'tls': 'off', 'user': '', 'password': '', 'base': 'pfc200', 'node': '', 'interval_ms': 500, 'channels': True,
            'analog': 'eng', 'write': True, 'on_loss': 'off', 'loss_s': 5}

def load():
    c = dict(DEFAULTS)
    try: c.update(json.loads(system.read(CONFIG, '{}')))
    except ValueError: pass
    return c
def node_name(c): return c['node'] or system.read('/proc/sys/kernel/hostname') or 'pfc200'

def tls_context(mode, ca=CA):
    """mode: system (public certificate), own (certificate file), insecure (encrypted, but anybody could be the other side)"""
    if mode == 'own': return ssl.create_default_context(cafile=ca)
    x = ssl.create_default_context()
    if mode == 'insecure': x.check_hostname = False; x.verify_mode = ssl.CERT_NONE
    return x


class Refused(ValueError): pass

def boolean(v):
    if isinstance(v, bool): return v
    if v in (0, 1): return bool(v)
    if isinstance(v, str) and v.lower() in ('on', 'off', 'true', 'false'): return v.lower() in ('on', 'true')
    raise Refused('a digital output takes true or false')

def is_number(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Bridge:
    def __init__(self):
        self.c = load(); self.iod = nodeio.Iod(); self.prefix = f"{self.c['base']}/{node_name(self.c)}" if self.c['base'] else node_name(self.c)
        self.inbox = queue.Queue(200); self.sent = {}; self.online = self.fresh = self.stop = False; self.error = None
        self.counts = {'published': 0, 'received': 0, 'refused': 0}; self.last_refused = ''; self.mods = []; self.sampler = system.Sampler()

    # --- called by paho's thread
    def on_connect(self, client, _, flags, reason, props):
        if reason.is_failure: self.error = str(reason); print('broker refused:', reason, flush=True); return
        self.error, self.online, self.fresh = None, True, True; print('connected to', self.c['host'], flush=True)
        client.subscribe([(f'{self.prefix}/{t}', 1) for t in ('get', *(('io/set', 'modules/+/set', 'modules/+/outputs/+/set') if self.c['write'] else ()))])
    def on_disconnect(self, client, _, flags, reason, props):
        if self.online: print('disconnected:', reason, flush=True)
        self.online = False; self.error = self.error or f'connection lost: {reason}'
    def on_message(self, client, _, m):
        # a stored command could switch outputs at every start, so only live ones count
        if m.retain: print('ignored a retained message on', m.topic, flush=True); return
        try: self.inbox.put_nowait((m.topic[len(self.prefix) + 1:], m.payload))
        except queue.Full: pass

    # --- publishing
    def publish(self, topic, value, retain=True):
        """Only when it changed. value None removes a stored topic."""
        text = '' if value is None else json.dumps(value, separators=(',', ':'), ensure_ascii=False)
        if retain and self.sent.get(topic) == text: return
        if self.client.publish(f'{self.prefix}/{topic}', text, 0 if retain else 1, retain).rc == 0:
            self.counts['published'] += 1
            if retain:
                if value is None: self.sent.pop(topic, None)
                else: self.sent[topic] = text

    def value(self, m, x):
        if nodeio.digital(m): return bool(x['v'])
        return x['eng'] if self.c['analog'] == 'eng' and 'eng' in x else x['v']

    def module(self, m):
        r = {'module': m['pos'], 'type': m['type'], 'inputs': {str(i + 1): self.value(m, x) for i, x in enumerate(m['ins'])}, 'outputs': {str(i + 1): self.value(m, x) for i, x in enumerate(m['outs'])}}
        if not nodeio.digital(m):
            if m['unit'] and self.c['analog'] == 'eng': r['unit'] = m['unit']
            r['raw_inputs'], r['raw_outputs'] = ({str(i + 1): x['v'] for i, x in enumerate(m[k])} for k in ('ins', 'outs'))
            bad = {str(i + 1): x['diag'] for i, x in enumerate(m['ins']) if 'diag' in x}
            if bad: r['faults'] = bad
        return r

    def why_not(self, s):
        """Reason why writing is not possible now, or None."""
        if not self.c['write']: return 'writing is switched off'
        if not s.get('running'): return 'the module bus is not running'
        return {'manual': 'manual mode is on', 'modbus': 'the Modbus server is on, MQTT can only read'}.get(s['writer'])

    def status(self, s):
        no = self.why_not(s); r = {'online': True, 'io_running': bool(s.get('running')), 'writable': no is None}
        if no: r['reason'] = no
        return r

    def listing(self):
        return {'node': node_name(self.c), 'modules': [{'module': m['pos'], 'type': m['type'], 'article': None if nodeio.digital(m) else m['key'], 'description': m['text'], 'id': m['id'], 'data': 'boolean' if nodeio.digital(m) else 'number',
                'unit': (m['unit'] or None) if self.c['analog'] == 'eng' else None, 'inputs': len(m['ins']), 'outputs': len(m['outs'])} for m in self.mods]}

    def io(self): return {'node': node_name(self.c), 'modules': {str(m['pos']): self.module(m) for m in self.mods}}

    def poll(self):
        # the lease: if this program or the broker goes away, the I/O service switches our outputs off
        lease = (None if self.c['on_loss'] == 'hold' else self.c['loss_s']) if self.online else None
        try: s = self.iod(op='status', **({'lease': lease} if self.online else {}))
        except OSError as e: s = {'running': False, 'error': str(e)}
        self.last = s
        if not self.online: return
        if self.fresh: self.fresh = False; self.sent.clear(); self.health_due = 0
        if s.get('running'): self.mods = nodeio.modules(s)
        self.publish('status', self.status(s))
        if not s.get('running'): return
        self.publish('modules', self.listing()); io = self.io(); self.publish('io', io); now = {'status', 'health', 'modules', 'io'}
        for n, m in io['modules'].items():
            self.publish(f'modules/{n}', m); now.add(f'modules/{n}')
            if self.c['channels']:
                for side in ('inputs', 'outputs'):
                    for ch, v in m[side].items(): t = f'modules/{n}/{side}/{ch}'; self.publish(t, v); now.add(t)
        for t in set(self.sent) - now: self.publish(t, None)          # a module was removed

    def health(self):
        s = self.last; now = self.sampler.now; checks = system.health(now, s if 'writer' in s else {'offline': s.get('error', 'not running'), 'running': False}, system.boot_device()['name'])
        i = system.info(); worst = next((x for x in ('critical', 'warning') if any(c['state'] == x for c in checks)), 'good')
        return {'state': worst, 'cpu_percent': now[0], 'memory_percent': now[1], 'storage_percent': now[2], 'load': round(i['load'][0], 2), 'uptime_s': i['uptime'], 'time': i['time'], 'model': i['model'],
                'system': i['os'], 'kernel': i['kernel'], 'boot_device': system.boot_device()['name'], 'network': {l['name']: l['addresses'] if l['up'] else None for l in i['links']}, 'checks': {c['name']: {'state': c['state'], 'text': c['text']} for c in checks}}

    # --- writing
    def items(self, n, change):
        """{"outputs": {"1": true}} for module n -> writes for the I/O service"""
        m = next((m for m in self.mods if str(m['pos']) == str(n)), None)
        if not m: raise Refused(f'there is no module {n}')
        if not isinstance(change, dict) or not change or set(change) - {'outputs', 'raw_outputs'}: raise Refused('use {"outputs": {"<channel>": value}}')
        r = []
        for kind, values in change.items():
            if not isinstance(values, dict): raise Refused(f'{kind} must be an object like {{"1": value}}')
            for ch, v in values.items():
                if not str(ch).isdecimal() or not 1 <= int(ch) <= len(m['outs']): raise Refused(f'module {n} has no output {ch}')
                at = m['outs'][int(ch) - 1]['at']
                if nodeio.digital(m): r.append({'bit': at, 'value': int(boolean(v))}); continue
                if not is_number(v): raise Refused('an analog output takes a number')
                if kind == 'outputs' and self.c['analog'] == 'eng' and m['type'] == 'AO' and 'eng' in m['outs'][int(ch) - 1]: v = nodeio.eng_to_raw(v, m['scaling'])
                elif int(v) != v or not -32768 <= v <= 65535: raise Refused('a raw value is a whole number from -32768 to 65535')
                r.append({'word': at, 'value': int(v) & 0xffff})
        if not r: raise Refused('no output given')
        return r

    def handle(self, topic, payload):
        self.counts['received'] += 1; a = {'topic': topic}
        try:
            text = payload[:20000].decode('utf-8', 'replace').strip()
            try: q = json.loads(text)
            except ValueError: q = text
            if isinstance(q, dict) and 'id' in q: a['id'] = q.pop('id')
            p = topic.split('/')
            if topic == 'get':
                what = q.get('get') if isinstance(q, dict) else q or 'io'
                if what not in ('status', 'health', 'modules', 'io'): raise Refused('get one of: status, health, modules, io')
                a['data'] = {'status': lambda: self.status(self.last), 'health': self.health, 'modules': self.listing, 'io': self.io}[what]()
            else:
                if len(p) == 5: w = self.items(p[1], {'outputs': {p[3]: q}})
                elif len(p) == 3: w = self.items(p[1], q)
                else:
                    if not isinstance(q, dict) or not isinstance(q.get('modules'), dict): raise Refused('use {"modules": {"<module>": {"outputs": {"<channel>": value}}}}')
                    w = [i for n, x in q['modules'].items() for i in self.items(n, x)]
                r = self.iod(op='mqtt_write', items=w)
                if 'error' in r: raise Refused(r['error'])
            a['ok'] = True
        except (ValueError, OSError) as e: a.update(ok=False, error=str(e)); self.counts['refused'] += 1; self.last_refused = f'{topic}: {e}'
        self.publish('reply', a, retain=False)

    def note(self):
        t = json.dumps({'connected': self.online, 'error': self.error, 'prefix': self.prefix, 'last_refused': self.last_refused, 'time': int(time.time()), **self.counts})
        with open(STATE + '.new', 'w') as f: f.write(t)
        os.replace(STATE + '.new', STATE)

    def run(self):
        c = self.c; self.client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f'pfc200-{node_name(c)}')
        self.client.on_connect, self.client.on_disconnect, self.client.on_message = self.on_connect, self.on_disconnect, self.on_message
        self.client.on_connect_fail = lambda *a: setattr(self, 'error', f"no connection to {c['host']} port {c['port']}")
        if c['user']: self.client.username_pw_set(c['user'], c['password'] or None)
        if c['tls'] != 'off': self.client.tls_set_context(tls_context(c['tls']))
        self.client.will_set(f'{self.prefix}/status', json.dumps({'online': False}), 1, True); self.client.reconnect_delay_set(1, 30)
        for s in (signal.SIGTERM, signal.SIGINT): signal.signal(s, lambda *a: setattr(self, 'stop', True))
        self.last = {}; self.health_due = 0; sample = note = due = 0
        self.client.connect_async(c['host'], c['port'], keepalive=max(5, min(30, c['loss_s']))); self.client.loop_start()
        while not self.stop:
            t = time.monotonic()
            if t >= sample: self.sampler.sample(); sample = t + 5
            if t >= due: self.poll(); due = time.monotonic() + c['interval_ms'] / 1000
            if self.online and t >= self.health_due: self.publish('health', self.health()); self.health_due = t + 30
            if t >= note: self.note(); note = t + 2
            try: topic, payload = self.inbox.get(timeout=max(0.01, min(0.5, due - time.monotonic())))
            except queue.Empty: continue
            self.handle(topic, payload); due = 0          # show the new state at once
        try: self.iod(op='status', lease=0)               # outputs that we set go off
        except OSError: pass
        if self.online: self.client.publish(f'{self.prefix}/status', json.dumps({'online': False}), 1, True).wait_for_publish(2)
        self.client.disconnect(); self.client.loop_stop(); self.online, self.error = False, 'stopped'; self.note()


if __name__ == '__main__': Bridge().run()
