"""The I/O modules as people see them: names, channels and engineering values, on top of the I/O service."""
import json, os, socket
from . import catalog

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
