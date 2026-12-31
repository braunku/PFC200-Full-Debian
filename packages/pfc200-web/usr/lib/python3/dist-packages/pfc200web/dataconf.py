"""What the data layer works with: devices with variables, global variables, mappings. Checks and conversions, no connections.

Every value has a reference: data/<path>, io/<module>/in|out|raw_in|raw_out/<channel>, dev/<device>/<variable>."""
import json, math, os, re, struct
from . import modbus, system

ETC = os.environ.get('PFC200_ETC', '/etc/pfc200')
CONFIG = f'{ETC}/data.json'
DEFAULTS = {'rev': 0, 'cycle_ms': 200, 'serial': {'baud': 9600, 'parity': 'E', 'stop': 1}, 'devices': [], 'globals': '{\n}', 'maps': [], 'mqtt': False, 'mqtt_write': True}
KINDS = ('modbus_tcp', 'modbus_rtu', 'eip')
# struct letter and bytes
TYPES = {'bool': ('', 0), 'int8': ('b', 1), 'uint8': ('B', 1), 'int16': ('h', 2), 'uint16': ('H', 2), 'int32': ('i', 4), 'uint32': ('I', 4), 'float32': ('f', 4), 'float64': ('d', 8)}
AREAS = {'coil': 1, 'discrete': 2, 'holding': 3, 'input': 4}      # with the function that reads them
MAX_DEVICES, MAX_VARS, MAX_GLOBALS, MAX_MAPS = 32, 500, 2000, 1000
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9 _.\-]{0,39}')


def load():
    c = json.loads(json.dumps(DEFAULTS))
    try: c.update(json.loads(system.read(CONFIG, '{}')))
    except ValueError: pass
    return c

def name(v, what):
    v = str(v or '').strip()
    if not NAME.fullmatch(v): raise ValueError(f'{what}: 1 to 40 letters, digits, spaces and . _ - only, beginning with a letter or digit')
    return v
def one_of(q, k, ok, default, where):
    v = q.get(k, default)
    if v not in ok: raise ValueError(f'{where}: {k} must be one of ' + ', '.join(map(str, ok)))
    return v
def real(q, k, default, where):
    v = q.get(k, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v): raise ValueError(f'{where}: {k} must be a number')
    return v


# --- devices
def variable(q, dev):
    n = name(q.get('name'), f'{dev["name"]}, name of a variable'); w = f'{dev["name"]}, {n}'; num = lambda k, lo, hi, d=None: whole(q, k, lo, hi, d, w)
    if '/' in n: raise ValueError(f'{w}: no / in names')
    v = {'name': n}
    if dev['kind'] == 'eip':
        v['area'] = one_of(q, 'area', ('in', 'out'), 'in', w); v['type'] = one_of(q, 'type', tuple(TYPES), 'bool', w); v['address'] = num('address', 0, 3999)
        v['access'] = 'r' if v['area'] == 'in' else 'rw'; size = TYPES[v['type']][1] or 1; have = dev['input_size' if v['area'] == 'in' else 'output_size']
        if v['address'] + size > have: raise ValueError(f'{w}: byte {v["address"] + size - 1} is behind the end, the {"input" if v["area"] == "in" else "output"} data has {have} bytes')
        if v['type'] == 'bool': v['bit'] = num('bit', 0, 7, 0)
    else:
        v['area'] = one_of(q, 'area', tuple(AREAS), 'holding', w); bits = v['area'] in ('coil', 'discrete')
        v['type'] = one_of(q, 'type', ('bool',) if bits else tuple(t for t in TYPES if t not in ('int8', 'uint8')), 'bool' if bits else 'uint16', w)
        n = words(v['type']); v['address'] = num('address', 0, 65536 - n)
        v['access'] = 'r' if v['area'] in ('discrete', 'input') else one_of(q, 'access', ('r', 'rw', 'w'), 'r', w)
        if v['type'] == 'bool' and not bits: v['bit'] = num('bit', 0, 15, 0)
        if n > 1: v['order'] = one_of(q, 'order', ('high', 'low'), 'high', w)          # which word comes first
        if v['access'] == 'w' and 'bit' in v: raise ValueError(f'{w}: a single bit in a register has to be read before it can be written, choose read and write')
    if v['type'] != 'bool':
        v['scale'], v['offset'] = real(q, 'scale', 1, w), real(q, 'offset', 0, w)
        if not v['scale']: raise ValueError(f'{w}: the factor must not be 0')
        v['unit'] = str(q.get('unit') or '').strip()[:12]
    return v
def whole(q, k, lo, hi, d, w):
    try: return modbus.number(q, k, lo, hi, d)
    except ValueError as e: raise ValueError(f'{w}: {e}') from None
def words(t): return max(1, TYPES[t][1] // 2)

def device(q):
    d = {'name': name(q.get('name'), 'name of a device'), 'kind': one_of(q, 'kind', KINDS, None, 'device'), 'on': bool(q.get('on', True))}; w = d['name']; num = lambda k, lo, hi, x: d.__setitem__(k, whole(q, k, lo, hi, x, w))
    if d['kind'] != 'modbus_rtu':
        d['host'] = str(q.get('host') or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9._:\-]{1,253}', d['host']): raise ValueError(f'{w}: enter a host name or IP address')
    if d['kind'] == 'eip':
        for k, lo, hi, x in (('output', 1, 65535, 101), ('output_size', 0, 4000, 0), ('input', 1, 65535, 104), ('input_size', 0, 4000, 0), ('config', 1, 65535, 100), ('rpi_ms', 5, 10000, 50)): num(k, lo, hi, x)
        d['header'], d['multicast'], d['heartbeat'] = bool(q.get('header', True)), bool(q.get('multicast')), bool(q.get('heartbeat'))
        if d['heartbeat']: d['output_size'] = 0
    else:
        if d['kind'] == 'modbus_tcp': num('port', 1, 65535, 502)
        num('unit', 0 if d['kind'] == 'modbus_tcp' else 1, 255 if d['kind'] == 'modbus_tcp' else 247, 1); num('scan_ms', 20, 3600000, 500); num('timeout', 50, 30000, 1000)
        d['cyclic'] = bool(q.get('cyclic'))         # write in every scan, not only changes
    vs = q.get('variables') or []
    if not isinstance(vs, list) or len(vs) > MAX_VARS: raise ValueError(f'{w}: at most {MAX_VARS} variables')
    d['variables'] = [variable(v, d) for v in vs]; unique([v['name'] for v in d['variables']], f'{w}: two variables are called')
    return d
def unique(l, text):
    seen = set()
    for n in l:
        if n in seen: raise ValueError(f'{text} "{n}"')
        seen.add(n)


# --- global variables: one JSON object
def parse_globals(text):
    """-> (object, {path: start value}). Lists are objects with the names 0, 1, 2"""
    def pairs(l): unique([k for k, _ in l], 'the same name is used twice in one object:'); return dict(l)
    try: o = json.loads(text or '{}', object_pairs_hook=pairs, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f'{c} is not possible')))
    except json.JSONDecodeError as e: raise ValueError(f'the JSON has a mistake in line {e.lineno}, column {e.colno}: {e.msg}') from None
    except RecursionError: raise ValueError('the objects are nested too deeply') from None
    if not isinstance(o, dict): raise ValueError('the global variables must be one object: { … }')
    flat = {}
    def walk(v, path):
        if isinstance(v, (dict, list)):
            if len(path) > 12: raise ValueError('the objects are nested too deeply')
            for k, x in (v.items() if isinstance(v, dict) else enumerate(v)):
                k = str(k)
                if not k or len(k) > 60 or k != k.strip() or re.search(r'[/+#$\x00-\x1f]', k): raise ValueError(f'"{k}" cannot be a name: no / + # $ and no spaces at the ends')
                if k == 'set': raise ValueError('"set" cannot be a name, MQTT uses it for writing')
                walk(x, path + (k,))
        elif v is None: raise ValueError(f'{"/".join(path)}: null has no type, use a number, a text, true or false')
        elif isinstance(v, float) and not math.isfinite(v): raise ValueError(f'{"/".join(path)}: the number is too large')
        else: flat['/'.join(path)] = v
    walk(o, ())
    if len(flat) > MAX_GLOBALS: raise ValueError(f'at most {MAX_GLOBALS} global variables')
    return o, flat

def build(o, values, path=()):
    """The object with the live values"""
    if isinstance(o, dict): return {k: build(v, values, path + (str(k),)) for k, v in o.items()}
    if isinstance(o, list): return [build(v, values, path + (str(i),)) for i, v in enumerate(o)]
    return values.get('/'.join(path), o)

def flatten(q, path=()):
    """Changes sent as an object -> {path: value}"""
    if isinstance(q, dict): return {k: v for a, b in q.items() for k, v in flatten(b, path + (str(a),)).items()}
    if isinstance(q, list): return {k: v for a, b in enumerate(q) for k, v in flatten(b, path + (str(a),)).items()}
    return {'/'.join(path): q}


def kind(v): return 'bool' if isinstance(v, bool) else 'text' if isinstance(v, str) else 'number'
def convert(v, to):
    """A value for a destination of the kind bool, number or text"""
    k = kind(v)
    if k == to: return v
    if to == 'text': return json.dumps(v)
    if to == 'bool':
        if k == 'number': return v != 0
        if v.strip().lower() in ('true', 'on', '1'): return True
        if v.strip().lower() in ('false', 'off', '0'): return False
        raise ValueError(f'"{v[:30]}" is not true or false')
    if k == 'bool': return int(v)
    try: r = float(v)
    except ValueError: raise ValueError(f'"{v[:30]}" is not a number') from None
    if not math.isfinite(r): raise ValueError('not a number')
    return int(r) if r == int(r) and abs(r) < 1 << 53 else r


# --- mappings
def reference(r, where):
    p = str(r or '').split('/')
    if p[0] == 'data' and len(p) > 1 or p[0] == 'dev' and len(p) == 3 and all(p) or p[0] == 'io' and len(p) == 4 and p[1].isdecimal() and p[3].isdecimal() and p[2] in ('in', 'out', 'raw_in', 'raw_out'): return '/'.join(p)
    raise ValueError(f'{where}: choose a variable on both sides')

def mapping(q, i):
    w = f'mapping {i + 1}'
    return {'left': reference(q.get('left'), w), 'right': reference(q.get('right'), w), 'to': one_of(q, 'to', ('right', 'left'), 'right', w), 'fault': one_of(q, 'fault', ('off', 'hold'), 'off', w), 'invert': bool(q.get('invert')), 'on': bool(q.get('on', True))}
def ends(m): return (m['left'], m['right']) if m['to'] == 'right' else (m['right'], m['left'])
def same_place(r):
    """raw_out and out are the same output"""
    p = r.split('/'); return '/'.join((*p[:2], p[2].replace('raw_', ''), p[3])) if p[0] == 'io' else r

def ordered(maps):
    """Mappings in an order in which every value passes a chain in one cycle. Refuses two sources and circles"""
    into = {}
    for i, m in enumerate(maps):
        if not m['on']: continue
        d = same_place(ends(m)[1])
        if d in into: raise ValueError(f'mappings {into[d] + 1} and {i + 1} both write to {d}, only one can')
        into[d] = i
    done, busy, order = set(), set(), []
    def visit(start):
        stack = [(start, False)]
        while stack:
            i, back = stack.pop()
            if back: busy.discard(i); done.add(i); order.append(i); continue
            if i in done: continue
            busy.add(i); stack.append((i, True)); j = into.get(same_place(ends(maps[i])[0]))
            if j in busy: raise ValueError(f'mapping {i + 1} closes a circle: a value would depend on itself')
            if j is not None: stack.append((j, False))
    for i in into.values(): visit(i)
    return order


def check(q, old=None):
    """Settings from the web page or a file -> clean settings. Raises ValueError with a text for people"""
    c = {**json.loads(json.dumps(old or load())), **{k: v for k, v in q.items() if k in DEFAULTS and k != 'rev'}}
    r = {'rev': c['rev'], 'cycle_ms': whole(c, 'cycle_ms', 50, 10000, 200, 'cycle'), 'mqtt': bool(c['mqtt']), 'mqtt_write': bool(c['mqtt_write'])}
    s = c['serial'] or {}; r['serial'] = {'baud': one_of(s, 'baud', modbus.BAUDS, 9600, 'serial port'), 'parity': one_of(s, 'parity', ('N', 'E', 'O'), 'E', 'serial port'), 'stop': one_of(s, 'stop', (1, 2), 1, 'serial port')}
    if not isinstance(c['devices'], list) or len(c['devices']) > MAX_DEVICES: raise ValueError(f'at most {MAX_DEVICES} devices')
    if not isinstance(c['maps'], list) or len(c['maps']) > MAX_MAPS: raise ValueError(f'at most {MAX_MAPS} mappings')
    r['devices'] = [device(d) for d in c['devices']]; unique([d['name'] for d in r['devices']], 'two devices are called')
    r['globals'] = str(c['globals']); parse_globals(r['globals'])
    r['maps'] = [mapping(m, i) for i, m in enumerate(c['maps'])]; ordered(r['maps'])
    return r

def writes_outputs(c): return any(m['on'] and ends(m)[1].startswith('io/') for m in c['maps'])


# --- values <-> bytes
def scaled(v, raw):
    if v['type'] == 'bool': return bool(raw)
    x = raw * v.get('scale', 1) + v.get('offset', 0)
    if isinstance(x, float):
        if not math.isfinite(x): raise ValueError('the device sends no valid number')
        x = float(f'{x:.7g}') if v['type'] == 'float32' or v['type'].startswith(('int', 'uint')) and abs(x) < 1e6 else x
    return x
def unscaled(v, x):
    """Value -> number for the device, or ValueError when it does not fit"""
    if v['type'] == 'bool': return convert(x, 'bool')
    x = convert(x, 'number'); r = (x - v.get('offset', 0)) / v.get('scale', 1) if v.get('scale', 1) != 1 or v.get('offset', 0) else x; letter, n = TYPES[v['type']]
    if letter in 'fd':
        try: struct.pack('<' + letter, r)
        except OverflowError: raise ValueError(f'{x:g} does not fit into {v["type"]}') from None
        return float(r)
    r = round(r); lo, hi = (0, (1 << 8 * n) - 1) if letter.isupper() else (-(1 << 8 * n - 1), (1 << 8 * n - 1) - 1)
    if not lo <= r <= hi: raise ValueError(f'{x:g} does not fit, {v["type"]} takes {scaled(v, lo):g} to {scaled(v, hi):g}')
    return r

def from_words(v, w):
    if v['type'] == 'bool': return bool(w[0] >> v.get('bit', 0) & 1)
    w = w if v.get('order', 'high') == 'high' else w[::-1]
    return scaled(v, struct.unpack('>' + TYPES[v['type']][0], struct.pack(f'>{len(w)}H', *w))[0])
def to_words(v, x):
    b = struct.pack('>' + TYPES[v['type']][0], unscaled(v, x)); w = list(struct.unpack(f'>{len(b) // 2}H', b))
    return w if v.get('order', 'high') == 'high' else w[::-1]
def from_bytes(v, b):
    if v['type'] == 'bool': return bool(b[v['address']] >> v.get('bit', 0) & 1)
    return scaled(v, struct.unpack_from('<' + TYPES[v['type']][0], b, v['address'])[0])
def into_bytes(v, x, b):
    if v['type'] == 'bool': m = 1 << v.get('bit', 0); a = v['address']; b[a] = b[a] | m if unscaled(v, x) else b[a] & ~m
    else: struct.pack_into('<' + TYPES[v['type']][0], b, v['address'], unscaled(v, x))


def blocks(variables):
    """Reads for a Modbus device: neighbours together, never addresses that nobody asked for"""
    r = []
    for area, fc in AREAS.items():
        limit = 2000 if fc < 3 else 125
        for v in sorted((v for v in variables if v['area'] == area and v['access'] != 'w'), key=lambda v: v['address']):
            end = v['address'] + words(v['type']); b = r[-1] if r and r[-1]['fc'] == fc else None
            if b and v['address'] <= b['addr'] + b['count'] and max(end, b['addr'] + b['count']) - b['addr'] <= limit: b['count'] = max(end - b['addr'], b['count']); b['variables'].append(v)
            else: r.append({'fc': fc, 'addr': v['address'], 'count': end - v['address'], 'variables': [v]})
    return r
