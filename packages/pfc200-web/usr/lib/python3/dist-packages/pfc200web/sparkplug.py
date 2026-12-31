"""Sparkplug B 3.0 edge node for pfc200-mqtt.

The controller is the edge node, every I/O module is a device ("module3"). The metrics have the names of the MQTT topics and
OPC UA nodes. Only the parts of the format that are needed are here; the field numbers are those of sparkplug_b.proto."""
import collections, json, math, struct, time
from .nodeio import Refused

NS = 'spBv1.0'
INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64, FLOAT, DOUBLE, BOOLEAN, STRING = range(1, 13)
TYPE = {'b': BOOLEAN, 'd': DOUBLE, 'i': INT64, 'u': UINT16, 's': STRING}
REBIRTH = 'Node Control/Rebirth'

# --- protocol buffers
def varint(n):
    b = bytearray()
    while n > 127: b.append(n & 127 | 128); n >>= 7
    b.append(n); return bytes(b)
def number(f, n): return varint(f << 3) + varint(n)
def data(f, b): return varint(f << 3 | 2) + varint(len(b)) + b
def value(first, kind, v):
    """The value field: int, long, float, double, boolean and string have consecutive numbers from "first" on"""
    if kind == BOOLEAN: return number(first + 4, int(v))
    if kind == STRING: return data(first + 5, str(v).encode())
    if kind == DOUBLE: return varint(first + 3 << 3 | 1) + struct.pack('<d', v)
    if kind in (INT64, UINT64): return number(first + 1, v & (1 << 64) - 1)
    return number(first, v & 0xffffffff)

def metric(name, kind, v, stamp, unit=''):
    b = data(1, name.encode()) + number(3, stamp) + number(4, kind)
    if unit: b += data(9, data(1, b'engUnit') + data(2, number(1, STRING) + value(3, STRING, unit)))
    return b + (number(7, 1) if v is None or isinstance(v, float) and not math.isfinite(v) else value(10, kind, v))
def payload(metrics, stamp, seq=None): return number(1, stamp) + b''.join(data(2, m) for m in metrics) + (b'' if seq is None else number(3, seq))

def fields(b):
    """(field number, value) of a message; numbers as int, the rest as bytes"""
    i, r = 0, []
    def take():
        nonlocal i
        n = s = 0
        while True:
            c = b[i]; i += 1; n |= (c & 127) << s; s += 7
            if c < 128: return n
            if s > 63: raise ValueError('damaged message')
    while i < len(b):
        k = take(); w = k & 7
        if w == 0: v = take()
        else:
            l = {1: 8, 5: 4}.get(w) or (take() if w == 2 else -1)
            if l < 0 or i + l > len(b): raise ValueError('damaged message')
            v = bytes(b[i:i + l]); i += l
        r.append((k >> 3, v))
    return r

def decode(b):
    """-> {'timestamp', 'seq', 'metrics': [{'name', 'alias', 'type', 'value', …}]}"""
    try:
        r = {'metrics': []}
        for f, v in fields(b):
            if f == 1: r['timestamp'] = v
            elif f == 3: r['seq'] = v
            elif f == 2:
                m = {'value': None}; kind = None
                for g, x in fields(v):
                    if g == 1: m['name'] = x.decode()
                    elif g == 2: m['alias'] = x
                    elif g == 3: m['timestamp'] = x
                    elif g == 4: m['type'] = kind = x
                    elif g == 10: m['value'] = x
                    elif g == 11: m['value'] = x
                    elif g == 12: m['value'] = struct.unpack('<f', x)[0]
                    elif g == 13: m['value'] = struct.unpack('<d', x)[0]
                    elif g == 14: m['value'] = bool(x)
                    elif g == 15: m['value'] = x.decode()
                bits = {INT8: 32, INT16: 32, INT32: 32, INT64: 64}.get(kind)       # negative numbers are sent as two's complement
                if bits and isinstance(m['value'], int):
                    if m['value'] >> bits - 1 & 1: m['value'] -= 1 << bits
                r['metrics'].append(m)
        return r
    except (IndexError, struct.error, UnicodeDecodeError, TypeError, AttributeError): raise ValueError('damaged message') from None


class Edge:
    """One edge node with its own connection to the broker, because its last will is the NDEATH message."""
    def __init__(self, c, node, name, counts, refused):
        self.c, self.node, self.name, self.counts, self.refused = c, node, name, counts, refused
        self.group, self.host = c['sp_group'], c['sp_host']; self.online = self.alive = self.ready = False; self.error = None
        self.bd, self.seq, self.inbox, self.shown, self.health, self.births = -1, 0, collections.deque(maxlen=200), {}, {}, 0
        self.host_online, self.host_time = not self.host, 0

    def topic(self, kind, device=None): return f'{NS}/{self.group}/{kind}/{self.name}' + (f'/{device}' if device else '')
    def state_topic(self): return f'{NS}/STATE/{self.host}'
    def death(self): t = now(); return payload([metric('bdSeq', INT64, self.bd, t)], t)

    # --- called by paho's thread
    def before(self, client, *_):
        """Every connection has a new number, in the last will and in the birth message"""
        self.bd = (self.bd + 1) % 256; client.will_set(self.topic('NDEATH'), self.death(), 1, False)
    def on_connect(self, client, _, flags, reason, props):
        if reason.is_failure: self.error = str(reason); print('sparkplug: broker refused:', reason, flush=True); return
        self.error = None; self.online = True; print('sparkplug: connected', flush=True)
        client.subscribe([(self.topic('NCMD'), 1), (self.topic('DCMD') + '/#', 1), *([(self.state_topic(), 1)] if self.host else [])])
    def on_subscribe(self, *_): self.ready = True              # the birth message must come after the subscriptions
    def on_disconnect(self, client, _, flags, reason, props):
        if self.online: print('sparkplug: disconnected:', reason, flush=True)
        self.online = self.alive = self.ready = False; self.host_online = not self.host
        if reason.is_failure: self.error = f'connection lost: {reason}'
    def on_message(self, client, _, m):
        if self.host and m.topic == self.state_topic():
            try: s = json.loads(m.payload); on, t = s['online'] is True, int(s.get('timestamp', 0))
            except (ValueError, KeyError, TypeError): return
            if t >= self.host_time: self.host_time, self.host_online = t, on
        elif not m.retain: self.inbox.append((m.topic, m.payload))

    # --- called by the main loop
    def start(self, client):
        self.client = client; client.on_pre_connect, client.on_connect, client.on_subscribe, client.on_disconnect, client.on_message = self.before, self.on_connect, self.on_subscribe, self.on_disconnect, self.on_message
        client.on_connect_fail = lambda *a: setattr(self, 'error', f"no connection to {self.c['host']} port {self.c['port']}")
        client.connect_async(self.c['host'], self.c['port'], keepalive=max(5, min(30, self.c['loss_s']))); client.loop_start()

    def send(self, kind, metrics, device=None):
        self.seq = 0 if kind == 'NBIRTH' else (self.seq + 1) % 256
        if self.client.publish(self.topic(kind, device), payload(metrics, now(), self.seq), 0, False).rc == 0: self.counts['published'] += 1

    def values(self):
        """{device or None: {name: (kind, value, unit)}}"""
        r = {None: {}}; units = {str(m['pos']): m['unit'] for m in self.node.mods} if self.node.real else {}
        for k, (y, v, _) in {**self.node.tree(), **self.health}.items():
            p = k.split('/', 2)
            if p[0] == 'modules': r.setdefault('module' + p[1], {})[p[2]] = (TYPE[y], v, units.get(p[1], '') if y == 'd' else '')
            else: r[None][k] = (TYPE[y], v, '')
        if not self.node.last.get('running'): r = {None: r[None]}       # no module bus, no devices
        return r

    def update(self):
        """Send what changed: births for everything new, deaths for what is gone, otherwise only new values"""
        if not (self.online and self.ready): return
        if not self.host_online:
            if self.alive: self.leave()
            return
        if not self.health: self.health = self.node.health_tree()
        new, t = self.values(), now(); shape = lambda d: {k: (x[0], x[2]) for k, x in d.items()}
        birth = lambda d: [metric(k, y, v, t, u) for k, (y, v, u) in d.items()]
        if not self.alive or shape(self.shown.get(None, {})) != shape(new[None]):
            self.alive = True; self.births += 1; self.shown = {}
            self.send('NBIRTH', [metric('bdSeq', INT64, self.bd, t), metric(REBIRTH, BOOLEAN, False, t), *birth(new[None])]); self.shown[None] = new[None]
        for d in [d for d in self.shown if d not in new]: self.send('DDEATH', [], d); del self.shown[d]
        for d, x in new.items():
            old = self.shown.get(d)
            if old is None or shape(old) != shape(x): self.send('DBIRTH', birth(x), d)
            else:
                m = [metric(k, y, v, t) for k, (y, v, _) in x.items() if v != old[k][1]]
                if m: self.send('DDATA' if d else 'NDATA', m, d)
            self.shown[d] = x

    def leave(self):
        """The primary host is gone: say goodbye and connect again, then wait for it"""
        print('sparkplug: primary host is offline', flush=True); self.alive = False
        self.client.publish(self.topic('NDEATH'), self.death(), 1, False).wait_for_publish(2); self.client.disconnect(); self.client.loop_stop()
        self.online = self.ready = False; self.start(self.client)

    def work(self):
        """Commands. True if something may have changed"""
        did = False
        while self.inbox:
            topic, b = self.inbox.popleft(); did = True; self.counts['received'] += 1
            try:
                p = topic.split('/'); m = decode(b)['metrics']
                if p[2] == 'NCMD' and any(x.get('name') == REBIRTH and x['value'] for x in m): self.alive = False; m = [x for x in m if x.get('name') != REBIRTH]
                if any('name' not in x for x in m): raise Refused('metrics need a name, this node has no aliases')
                if p[2] == 'DCMD':
                    out = {'outputs': {}, 'raw_outputs': {}}
                    for x in m:
                        kind, _, ch = x['name'].partition('/')
                        if kind not in out: raise Refused(f"{x['name']} cannot be written")
                        out[kind][ch] = x['value']
                    if m: self.write_module(p[4], {k: v for k, v in out.items() if v})
                else:
                    for x in m:
                        n = x['name'].split('/')
                        if x['name'] == 'panel/run': self.node.write_panel({'run': x['value']})
                        elif n[:2] == ['panel', 'leds'] and len(n) == 3: self.node.write_panel({'leds': {n[2]: x['value']}})
                        else: raise Refused(f"{x['name']} cannot be written")
            except (ValueError, OSError, IndexError) as e: self.refused(topic, e); print('sparkplug: refused', topic, e, flush=True)
        return did
    def write_module(self, device, change):
        if not device.startswith('module'): raise Refused(f'there is no device {device}')
        if not self.node.may_write: raise Refused('writing is switched off')
        self.node.write(self.node.items(device[6:], change))

    def status(self): return {'connected': self.online, 'born': self.alive, 'waiting': self.online and not self.host_online, 'group': self.group, 'node': self.name, 'births': self.births, 'error': self.error}
    def close(self):
        if self.alive: self.client.publish(self.topic('NDEATH'), self.death(), 1, False).wait_for_publish(2)
        self.client.disconnect(); self.client.loop_stop()

def now(): return int(time.time() * 1000)
