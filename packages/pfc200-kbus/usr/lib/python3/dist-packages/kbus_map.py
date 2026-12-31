"""Where each module's process data sits in the raw KBUS frame.

The bus co-processor reports for every module its position in the frame, its size, its type and a few
registers. This turns that into a process image: word-sized modules first, digital bits after them.
"""

class Unsupported(ValueError): pass

NO_STATUS = {1, 3, 5}      # data types that hide the module's control/status byte
BYTES, WORDS, LONGS = {1, 2, 32}, {3}, {5}
MIXED2, MIXED4 = {0, 4, 7, 38}, {6, 8}


class Slot:
    """bit positions of one image byte: frame bit position, multiplex cycle, image byte"""
    __slots__ = ('pos', 'mux', 'off', 'high')
    def __init__(self, pos, mux): self.pos, self.mux, self.off, self.high = pos, mux, 0, 0


def _step(slot, part, off):
    if part: return off + 1
    if slot.high:                       # status byte: padded so that the data starts on a word
        slot.off += 2; slot.high = 0; off += 1
    return off + 2


def _complex(m, out, off, slots):
    r11, r12, r13 = m['r11'], m['r12'], m['r13']
    kind = r13 & 0xff
    if r12 == 0:
        size, status = m['bits'] >> 3, 1
    else:
        if not (r12 >> 8 if out else r12) & 0x7f: return off
        size, status = r12 >> 8 & 0x7f, r12 >> 15
        if not r13 & 0x8000: size >>= 3
    if kind in NO_STATUS: status = 0
    if kind not in BYTES | WORDS | LONGS | MIXED2 | MIXED4: raise Unsupported(f'data type {kind}')
    channels = r11 >> 8 & 31
    total = size * channels
    data = total - status * channels
    if m['pos'] == 0: return off + data + (data & 1)
    width = m['r10'] & 0xff
    if r13 & 0x8000: width *= 8
    if out and r13 & 0x2000 and (m['r33'] >> 8 & 0x7f): raise Unsupported('mailbox module')
    top = m['pos'] + width
    pos, mux, ch, part = top - 8, 0, 0, 0
    for n in range(total):
        if part or not status or ch >= channels:
            s = Slot(pos, mux); slots.append(s)
            if ch < channels:
                s.off, s.high = off & ~1, off & 1
                if kind in BYTES:
                    off += 2 if kind == 2 and part == 0 and r13 & 0x2000 else 1
                elif kind in WORDS: off = _step(s, (part & 1) + 1, off)
                elif kind in LONGS: off = _step(s, (part & 3) + 1, off)
                else:
                    step, p = (4 if kind in MIXED4 else 2), part
                    if kind == 38 and p > 2:
                        p -= 2
                        if p > 4: step = 4
                        else: step = 2
                    while p > step: p -= step
                    off = _step(s, p, off)
        n += 1
        if ch < channels:
            part = n % size
            if part == 0:
                ch += 1
                if ch < channels and (pos - m['pos']) >> 3 < size: mux += 1; pos = top
        else: part += 1
        if m['pos'] < pos: pos -= 8
        else: pos = top - 8; mux += 1
    return off


def _digital_size(m, out):
    k, bits = m['kind'] & 15, m['bits']
    if out: return bits if k & 2 else 0
    return bits if k in (0, 1, 3, 5, 7, 11, 15) or (k == 14 and bits == 8) else 0     # data bits, then diagnostic bits


def layout(modules, out, out_offset=0):
    """-> (image size in bits, first digital bit, {image bit: (mux, frame byte, mask)}, [(start bit, bits) per module])"""
    shift = out_offset if out else 0
    table, spans, off = {}, [(0, 0)] * len(modules), 0
    for i, m in enumerate(modules):
        if m['kind'] & 0x80 and m['kind'] & (2 if out else 1):
            slots, start = [], off
            off = _complex(m, out, off, slots)
            spans[i] = (start * 8, (off - start) * 8)
            for s in slots:
                p, b = s.pos + shift, (s.off + (s.high >> 0)) * 8
                for k in range(8): table[b + k] = (s.mux, p >> 3 ^ 1, 1 << k)
    off += off & 1
    bit = first = off * 8
    for i, m in enumerate(modules):
        if m['kind'] & 0x80: continue
        n = _digital_size(m, out)
        if not n: continue
        spans[i] = (bit, n)
        for k in range(n):
            if m['pos']:
                p = m['pos'] + shift + k
                table[bit] = (0, p >> 3 ^ 1, 0x80 >> (p & 7))
            bit += 1
    return bit, first, table, spans
