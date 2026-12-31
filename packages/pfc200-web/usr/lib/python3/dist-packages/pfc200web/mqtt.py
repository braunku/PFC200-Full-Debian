"""pfc200-mqtt: publishes the I/O modules and the state of the controller by MQTT and accepts writes.

Topics, below <base>/<node>/ (docs/MQTT.md has the complete description):
  status  health  modules  io  modules/<n>  modules/<n>/inputs/<ch>  modules/<n>/outputs/<ch>
  panel  panel/run  panel/switch  panel/leds/<led>
  io/set  modules/<n>/set  modules/<n>/outputs/<ch>/set  panel/set  panel/run/set  panel/leds/<led>/set  get      written by others
  reply                                                                  answer to each of these

Sparkplug B is a second connection to the same broker, see sparkplug.py."""
import json, os, queue, signal, ssl, sys, time
import paho.mqtt.client as paho
from . import nodeio, sparkplug
from .nodeio import Refused

ETC = os.environ.get('PFC200_ETC', '/etc/pfc200')
CONFIG, CA, STATE = f'{ETC}/mqtt.json', f'{ETC}/mqtt-ca.pem', os.environ.get('PFC200_MQTT_STATE', '/run/pfc200-mqtt.json')
DEFAULTS = {'host': '127.0.0.1', 'port': 1883, 'tls': 'off', 'user': '', 'password': '', 'base': 'pfc200', 'node': '', 'interval_ms': 500, 'channels': True,
            'analog': 'eng', 'write': True, 'on_loss': 'off', 'loss_s': 5, 'json': True, 'sparkplug': False, 'sp_group': 'PFC200', 'sp_node': '', 'sp_host': ''}

READ = ('status', 'health', 'modules', 'io', 'panel')

def load():
    c = dict(DEFAULTS)
    try: c.update(json.loads(nodeio.system.read(CONFIG, '{}')))
    except ValueError: pass
    return c
def node_name(c): return c['node'] or nodeio.system.read('/proc/sys/kernel/hostname') or 'pfc200'

def tls_context(mode, ca=CA):
    """mode: system (public certificate), own (certificate file), insecure (encrypted, but anybody could be the other side)"""
    if mode == 'own': return ssl.create_default_context(cafile=ca)
    x = ssl.create_default_context()
    if mode == 'insecure': x.check_hostname = False; x.verify_mode = ssl.CERT_NONE
    return x


def connection(c, name):
    x = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=name)
    if c['user']: x.username_pw_set(c['user'], c['password'] or None)
    if c['tls'] != 'off': x.tls_set_context(tls_context(c['tls']))
    x.reconnect_delay_set(1, 30); return x


class Bridge:
    def __init__(self):
        self.c = load(); self.node = nodeio.Node('mqtt', node_name(self.c), self.c['analog'] == 'eng', self.c['write'], 'MQTT'); self.prefix = f"{self.c['base']}/{node_name(self.c)}" if self.c['base'] else node_name(self.c)
        self.inbox = queue.Queue(200); self.sent = {}; self.online = self.fresh = self.stop = False; self.error = None
        self.counts = {'published': 0, 'received': 0, 'refused': 0}; self.last_refused = ''
        self.edge = sparkplug.Edge(self.c, self.node, self.c['sp_node'] or node_name(self.c), self.counts, self.refused) if self.c['sparkplug'] else None
    def refused(self, topic, e): self.counts['refused'] += 1; self.last_refused = f'{topic}: {e}'

    # --- called by paho's thread
    def on_connect(self, client, _, flags, reason, props):
        if reason.is_failure: self.error = str(reason); print('broker refused:', reason, flush=True); return
        self.error, self.online, self.fresh = None, True, True; print('connected to', self.c['host'], flush=True)
        client.subscribe([(f'{self.prefix}/{t}', 1) for t in ('get', *(('io/set', 'modules/+/set', 'modules/+/outputs/+/set', 'panel/set', 'panel/run/set', 'panel/leds/+/set') if self.c['write'] else ()))])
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

    def poll(self):
        # the lease: if this program or the broker goes away, the I/O service switches our outputs off
        lease = (None if self.c['on_loss'] == 'hold' else self.c['loss_s']) if self.online or self.edge and self.edge.alive else None
        s = self.node.poll(**({'lease': lease} if self.online or self.edge and self.edge.alive else {}))
        if self.edge: self.edge.update()
        if not self.online: return
        if self.fresh: self.fresh = False; self.sent.clear(); self.health_due = 0
        n = self.node; self.publish('status', n.status()); now = {'status', 'health', 'modules', 'io', 'panel'}; p = n.panel(); one = self.c['channels']
        if p:
            self.publish('panel', p)
            if one:
                for t, v in (('panel/run', p['switch']['run']), ('panel/switch', p['switch']['position']), *((f'panel/leds/{k}', v) for k, v in p['leds'].items() if k != 'mode')): self.publish(t, v); now.add(t)
        if not s.get('running'): return
        self.publish('modules', n.listing()); io = n.io(); self.publish('io', io)
        for n, m in io['modules'].items():
            self.publish(f'modules/{n}', m); now.add(f'modules/{n}')
            if one:
                for side in ('inputs', 'outputs'):
                    for ch, v in m[side].items(): t = f'modules/{n}/{side}/{ch}'; self.publish(t, v); now.add(t)
        for t in set(self.sent) - now: self.publish(t, None)          # a module was removed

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
                if what not in READ: raise Refused('get one of: ' + ', '.join(READ))
                a['data'] = {'status': self.node.status, 'health': self.node.health, 'modules': self.node.listing, 'io': self.node.io, 'panel': self.node.panel}[what]()
            elif p[0] == 'panel': self.node.write_panel(q if len(p) == 2 else {'run': q} if p[1] == 'run' else {'leds': {p[2]: q}})
            else:
                if len(p) == 5: w = self.node.items(p[1], {'outputs': {p[3]: q}})
                elif len(p) == 3: w = self.node.items(p[1], q)
                else:
                    if not isinstance(q, dict) or not isinstance(q.get('modules'), dict): raise Refused('use {"modules": {"<module>": {"outputs": {"<channel>": value}}}}')
                    w = [i for n, x in q['modules'].items() for i in self.node.items(n, x)]
                self.node.write(w)
            a['ok'] = True
        except (ValueError, OSError) as e: a.update(ok=False, error=str(e)); self.refused(topic, e)
        self.publish('reply', a, retain=False)

    def note(self):
        t = json.dumps({'connected': (self.online or not self.c['json']) and (not self.edge or self.edge.online), 'error': self.error or self.edge and self.edge.error, 'sparkplug': self.edge and self.edge.status(), 'prefix': self.prefix, 'last_refused': self.last_refused, 'time': int(time.time()), **self.counts})
        with open(STATE + '.new', 'w') as f: f.write(t)
        os.replace(STATE + '.new', STATE)

    def run(self):
        c = self.c; self.client = connection(c, f'pfc200-{node_name(c)}')
        self.client.on_connect, self.client.on_disconnect, self.client.on_message = self.on_connect, self.on_disconnect, self.on_message
        self.client.on_connect_fail = lambda *a: setattr(self, 'error', f"no connection to {c['host']} port {c['port']}")
        self.client.will_set(f'{self.prefix}/status', json.dumps({'online': False}), 1, True)
        for s in (signal.SIGTERM, signal.SIGINT): signal.signal(s, lambda *a: setattr(self, 'stop', True))
        self.health_due = 0; sample = note = due = 0
        if c['json']: self.client.connect_async(c['host'], c['port'], keepalive=max(5, min(30, c['loss_s']))); self.client.loop_start()
        if self.edge: self.edge.start(connection(c, f'pfc200-{node_name(c)}-sparkplug'))
        while not self.stop:
            t = time.monotonic()
            if t >= sample: self.node.sampler.sample(); sample = t + 5
            if t >= due: self.poll(); due = time.monotonic() + c['interval_ms'] / 1000
            if t >= self.health_due and (self.online or self.edge and self.edge.alive):
                if self.online: self.publish('health', self.node.health())
                if self.edge: self.edge.health = self.node.health_tree()
                self.health_due = t + 30
            if self.edge and self.edge.work(): due = 0
            if t >= note: self.note(); note = t + 2
            try: topic, payload = self.inbox.get(timeout=max(0.01, min(0.5, due - time.monotonic())))
            except queue.Empty: continue
            self.handle(topic, payload); due = 0          # show the new state at once
        try: self.node.iod(op='status', source='mqtt', lease=0)               # outputs that we set go off
        except OSError: pass
        if self.online: self.client.publish(f'{self.prefix}/status', json.dumps({'online': False}), 1, True).wait_for_publish(2)
        if self.edge: self.edge.close()
        self.client.disconnect(); self.client.loop_stop(); self.online, self.error = False, 'stopped'; self.note()


if __name__ == '__main__': Bridge().run()
