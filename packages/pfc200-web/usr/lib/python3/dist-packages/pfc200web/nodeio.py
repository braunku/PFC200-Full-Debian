"""The I/O modules as people see them: names, channels and engineering values, on top of the I/O service."""
import json, math, os, socket
from . import catalog, system

IOD = os.environ.get('PFC200_IOD_SOCKET', '/run/pfc200-iod.sock')
# Digital modules report only their size, so this is a guess that can be changed on the Setup page.
PARTS = {'DI2': '750-400', 'DI4': '750-402', 'DI8': '750-430', 'DI16': '750-1405', 'DO2': '750-501', 'DO4': '750-504', 'DO8': '750-530', 'DO16': '750-1504'}


class Iod:
    """Blocking connection to the I/O service, for programs without asyncio."""
    def __init__(self): self.f = None
    def __call__(self, **q):
        for again in (True, False):
            try:
                if not self.f:
                    with socket.socket(socket.AF_UNIX) as s: s.settimeout(5); s.connect(IOD); self.f = s.makefile('rw')
                self.f.write(json.dumps(q) + '\n'); self.f.flush(); return json.loads(self.f.readline())
            except (OSError, ValueError):
                try: self.f and self.f.close()      # tries to send what is left
                except OSError: pass
                self.f = None
                if not again: raise OSError('the I/O service is not running') from None


def digital(m): return bool(m['id'] & 0x8000)

def describe(pos, m, img):
    """Catalog texts plus live values. The sizes come from the bus, not from the catalog."""
    c = catalog.decode_module(pos, m['id']); d = digital(m)
    r = {'pos': pos, 'key': c.key, 'text': c.description if c.known else 'Not in the module list, raw values only', 'type': c.kind, 'unit': '', 'diag': '' if d else c.diag, 'scaling': None if d else c.scaling}
    for side in ('in', 'out'):
        start, n = m[side]; data = bytes.fromhex(img[side]); first = img[side + '_first']; ch = []
        if n and d: ch = [{'at': start - first + i, 'v': data[(start + i) >> 3] >> ((start + i) & 7) & 1} for i in range(n)]
        elif n:
            for w in range(start // 16, (start + n) // 16):
                v = data[w * 2] | data[w * 2 + 1] << 8; x = {'at': w, 'v': v}
                eng = catalog.raw_to_eng(v, c.scaling) if c.kind == ('AI' if side == 'in' else 'AO') else None
                if eng is not None: x['eng'] = eng; r['unit'] = c.unit
                g = catalog.channel_diag(v, c.diag) if side == 'in' else None
                if g: x['diag'] = g['text']
                ch.append(x)
        r[side + 's'] = ch
    if d and r['ins'] and r['outs']: r['type'] = 'DIO'      # also output modules with diagnostic bits
    return r

def modules(status): return [{**m, **describe(i + 1, m, status['image'])} for i, m in enumerate(status['modules'])] if status.get('running') else []


def eng_to_raw(v, s):
    """Engineering value -> raw word, for analog outputs. The reverse of catalog.raw_to_eng."""
    full, top, zero = s.get('raw_full') or 0, s.get('eng_full') or 0, s.get('eng_zero') or 0
    if s.get('scale'): raw, low, high = v / s['scale'], -32768, 32767
    elif not full or not top: raise ValueError('this module has no known scaling, use the raw value')
    elif s.get('signed'): raw, low, high = v / top * full, -full, full
    else: raw, low, high = (v - zero) / (top - zero) * full, 0, full
    raw = round(raw)
    if not low <= raw <= high: raise ValueError(f'{v:g} is outside the range of this output')
    return raw & 0xffff


class Refused(ValueError): pass

def boolean(v):
    if isinstance(v, bool): return v
    if v in (0, 1): return bool(v)
    if isinstance(v, str) and v.lower() in ('on', 'off', 'true', 'false'): return v.lower() in ('on', 'true')
    raise Refused('a digital output takes true or false')
def is_number(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Node:
    """The controller as MQTT and OPC UA show it: the same names, values and rules in both."""
    WRITER = {'manual': 'manual mode is on', 'modbus': 'the Modbus server is on', 'eip': 'EtherNet/IP sets the outputs', 'opcua': 'OPC UA sets the outputs', 'data': 'the data layer sets the outputs', 'mqtt': 'MQTT sets the outputs'}
    def __init__(self, source, name, real, write, label):
        """source: mqtt or opcua; real: analog values with units, otherwise raw; write: other devices may write"""
        self.source, self.name, self.real, self.may_write, self.label = source, name, real, write, label
        self.iod, self.mods, self.last, self.sampler = Iod(), [], {}, system.Sampler()

    def poll(self, **lease):
        try: self.last = self.iod(op='status', source=self.source, **lease)
        except OSError as e: self.last = {'running': False, 'error': str(e)}
        if self.last.get('running'): self.mods = modules(self.last)
        return self.last

    def value(self, m, x):
        if digital(m): return bool(x['v'])
        return x['eng'] if self.real and 'eng' in x else x['v']

    def module(self, m):
        r = {'module': m['pos'], 'type': m['type'], 'inputs': {str(i + 1): self.value(m, x) for i, x in enumerate(m['ins'])}, 'outputs': {str(i + 1): self.value(m, x) for i, x in enumerate(m['outs'])}}
        if not digital(m):
            if m['unit'] and self.real: r['unit'] = m['unit']
            r['raw_inputs'], r['raw_outputs'] = ({str(i + 1): x['v'] for i, x in enumerate(m[k])} for k in ('ins', 'outs'))
            bad = {str(i + 1): x['diag'] for i, x in enumerate(m['ins']) if 'diag' in x}
            if bad: r['faults'] = bad
        return r

    def why_not(self):
        """Reason why writing is not possible now, or None."""
        s = self.last
        if not self.may_write: return 'writing is switched off'
        if not s.get('running'): return 'the module bus is not running'
        if 'outputs' in s['panel']['switch']['blocked']: return 'the controller is at STOP'
        return None if s['writer'] == self.source else f"{self.WRITER[s['writer']]}, {self.label} can only read"

    def status(self):
        no = self.why_not(); r = {'online': True, 'io_running': bool(self.last.get('running')), 'writable': no is None}
        if no: r['reason'] = no
        return r

    def listing(self):
        return {'node': self.name, 'modules': [{'module': m['pos'], 'type': m['type'], 'article': None if digital(m) else m['key'], 'description': m['text'], 'id': m['id'], 'data': 'boolean' if digital(m) else 'number',
                'unit': (m['unit'] or None) if self.real else None, 'inputs': len(m['ins']), 'outputs': len(m['outs'])} for m in self.mods]}
    def io(self): return {'node': self.name, 'modules': {str(m['pos']): self.module(m) for m in self.mods}}

    def panel(self):
        p = self.last.get('panel')
        if not p: return None
        return {'switch': {k: p['switch'][k] for k in ('position', 'mode', 'run', 'rst')}, 'leds': p['leds']}

    def health(self):
        s = self.last; now = self.sampler.now; checks = system.health(now, s if 'writer' in s else {'offline': s.get('error', 'not running'), 'running': False}, system.boot_device()['name'])
        i = system.info(); worst = next((x for x in ('critical', 'warning') if any(c['state'] == x for c in checks)), 'good')
        return {'state': worst, 'cpu_percent': now[0], 'memory_percent': now[1], 'storage_percent': now[2], 'load': round(i['load'][0], 2), 'uptime_s': i['uptime'], 'time': i['time'], 'model': i['model'],
                'system': i['os'], 'kernel': i['kernel'], 'boot_device': system.boot_device()['name'], 'network': {l['name']: l['addresses'] if l['up'] else None for l in i['links']}, 'checks': {c['name']: {'state': c['state'], 'text': c['text']} for c in checks}}

    # --- everything as {path: (type, value, writable)} for OPC UA and Sparkplug. Types: b bool, d double, i int64, u uint16, s string
    def tree(self):
        s = self.status(); t = {}; w = self.may_write
        for k in ('online', 'io_running', 'writable'): t[f'status/{k}'] = ('b', s[k], 0)
        t['status/reason'] = ('s', s.get('reason', ''), 0)
        p = self.panel()
        if p:
            for k, y in (('position', 's'), ('mode', 's'), ('rst', 'b')): t[f'panel/switch/{k}'] = (y, p['switch'][k], 0)
            t['panel/run'] = ('b', p['switch']['run'], w)
            for k, v in p['leds'].items(): t[f'panel/leds/{k}'] = ('s', v, w and k != 'mode')
        for m, l in zip(self.mods, self.listing()['modules']):
            b = f"modules/{m['pos']}"; v = self.module(m); d = digital(m)
            for k in ('type', 'article', 'description', 'unit'): t[f'{b}/{k}'] = ('s', l[k] or '', 0)
            t[f'{b}/id'] = ('u', m['id'], 0)
            for side, xs in (('inputs', m['ins']), ('outputs', m['outs'])):
                for i, x in enumerate(xs): t[f'{b}/{side}/{i + 1}'] = ('b' if d else 'd' if self.real and 'eng' in x else 'u', v[side][str(i + 1)], w and side == 'outputs')
                if not d:
                    for i, x in enumerate(xs): t[f'{b}/raw_{side}/{i + 1}'] = ('u', x['v'], w and side == 'outputs')
            if not d and m['diag']:
                for i, x in enumerate(m['ins']): t[f'{b}/faults/{i + 1}'] = ('s', x.get('diag', ''), 0)
        return t
    def health_tree(self):
        h = self.health(); t = {}
        for k, v in h.items():
            if k in ('network', 'checks'): continue
            t[f'health/{k}'] = ('s' if isinstance(v, str) else 'i' if k in ('uptime_s', 'time') else 'd', v if v is not None else 0, 0)
        for k, v in h['network'].items(): t[f'health/network/{k}'] = ('s', ', '.join(v) if v else '', 0)
        for k, v in h['checks'].items(): t[f'health/checks/{k}/state'] = ('s', v['state'], 0); t[f'health/checks/{k}/text'] = ('s', v['text'], 0)
        return t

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
                if digital(m): r.append({'bit': at, 'value': int(boolean(v))}); continue
                if not is_number(v): raise Refused('an analog output takes a number')
                if kind == 'outputs' and self.real and m['type'] == 'AO' and 'eng' in m['outs'][int(ch) - 1]: v = eng_to_raw(v, m['scaling'])
                elif int(v) != v or not -32768 <= v <= 65535: raise Refused('a raw value is a whole number from -32768 to 65535')
                r.append({'word': at, 'value': int(v) & 0xffff})
        if not r: raise Refused('no output given')
        return r

    def write(self, items):
        r = self.iod(op='source_write', source=self.source, items=items)
        if 'error' in r: raise Refused(r['error'])

    def write_panel(self, change):
        """{"run": true, "leds": {"u1": "red"}}"""
        if not self.may_write: raise Refused('writing is switched off')
        if not isinstance(change, dict) or not change or set(change) - {'run', 'leds'} or not isinstance(change.get('leds', {}), dict): raise Refused('use {"run": true, "leds": {"u1": "green"}}')
        if 'run' in change: change = {**change, 'run': boolean(change['run'])}
        r = self.iod(op='panel', **change)
        if 'error' in r: raise Refused(r['error'])
