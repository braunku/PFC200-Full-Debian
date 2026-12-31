"""KBUS access through /dev/kbus0, no WAGO software needed.

    import kbus
    b = kbus.KBus()                     # stop the I/O service first: systemctl stop pfc200-iod
    b.set_bit(0, 1)                     # digital output channel 1 on
    b.hold(2)                           # keep the bus running; see docs/KBUS.md
    print(b.input_image())              # words first, then digital bits, like a fieldbus coupler
"""
import ctypes, fcntl, os, struct, time
import kbus_map

DATA, CMD = 0x40184b01, 0x401c4b02
STATUS, TERM_POS, TERM_BITS, TERM_KIND, TERM_REG = 0xb0, 0xc1, 0xc2, 0xc3, 0xc4
REGISTERS = (10, 11, 12, 13, 33, 30, 8)

# register 8 -> article number, for modules without their number in register 30
ARTICLES = {6021: 653, 6011: 651, 6001: 650, 5111: 634, 5101: 631, 5001: 630, 4034: 557, 4032: 556, 4024: 555,
    4022: 554, 4014: 553, 4012: 552, 4004: 551, 4002: 550, 3351: 491, 3312: 469, 3302: 462, 3202: 461, 3064: 468,
    3062: 467, 3052: 466, 3042: 465, 3024: 455, 3022: 454, 3014: 453, 3012: 452, 3004: 457, 3002: 456, 2502: 511,
    1501: 404}


class KBusError(OSError): pass
class Busy(KBusError): pass        # another program has the bus


def module_id(m):
    """The word a coupler reports for this module: article number, or 0x8000 | bits | in/out for digital ones."""
    if not m['kind'] & 0x80: return 0x8000 | (m['bits'] & 0x7f) << 8 | m['kind'] & 3
    if m['r30']: return m['r30'] // 10
    return ARTICLES.get(m['r8'], m['r8'])


class Image:
    """Process image on top of raw bus frames. Subclasses set count, size, mux and modules."""
    def setup(self, out_offset):
        self.in_bits, self.in_first, self._in, self.in_spans = kbus_map.layout(self.modules, False)
        self.out_bits, self.out_first, self._out, self.out_spans = kbus_map.layout(self.modules, True, out_offset)
        n = self.size * self.mux
        self._in = {b: (c * self.size + i, k) for b, (c, i, k) in self._in.items() if c < self.mux and i < self.size}
        # digital outputs are repeated in every multiplex cycle, otherwise they would drop in between
        self._out = {b: ([x * self.size + i for x in (range(self.mux) if b >= self.out_first else (c,))], k)
                     for b, (c, i, k) in self._out.items() if c < self.mux and i < self.size}
        self.tx, self.rx = bytearray(n), bytes(n)
        self.outputs = bytearray((self.out_bits + 15) // 16 * 2)

    def set_bit(self, channel, value):
        """Digital output by index over all digital outputs, 0 = first channel of the first module."""
        if not 0 <= channel < self.out_bits - self.out_first: raise IndexError('no such output')
        self._put(self.out_first + channel, value)

    def set_word(self, index, value):
        """Word of the output image: analog modules first, then the digital outputs."""
        if not 0 <= index < len(self.outputs) // 2: raise IndexError('no such output word')
        for k in range(16):
            if index * 16 + k < self.out_bits: self._put(index * 16 + k, value >> k & 1)

    def _put(self, bit, value):
        byte, mask = bit >> 3, 1 << (bit & 7)
        self.outputs[byte] = self.outputs[byte] | mask if value else self.outputs[byte] & ~mask
        if bit in self._out:
            idx, m = self._out[bit]
            for i in idx: self.tx[i] = self.tx[i] | m if value else self.tx[i] & ~m

    def clear(self):
        self.outputs[:] = bytes(len(self.outputs)); self.tx[:] = bytes(len(self.tx))

    def input_image(self, rx=None):
        rx = self.rx if rx is None else rx
        r = bytearray((self.in_bits + 15) // 16 * 2)
        for b, (i, m) in self._in.items():
            if rx[i] & m: r[b >> 3] |= 1 << (b & 7)
        return r


class KBus(Image):
    def __init__(self, dev='/dev/kbus0'):
        self.fd = os.open(dev, os.O_RDWR | os.O_CLOEXEC)
        try:
            try: fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise Busy('the bus is in use by another program; if it is the I/O service: systemctl stop pfc200-iod') from None
            os.write(self.fd, struct.pack('=I', 1))          # ready interrupt on
            s = self.status()
            self.count, self.size, self.mux = s[0], s[1], max(1, s[3])
            cols = {'pos': TERM_POS, 'bits': TERM_BITS, 'kind': TERM_KIND}
            data = {k: self.command(c, self.count) if self.count else () for k, c in cols.items()}
            for r in REGISTERS: data[f'r{r}'] = self.command(TERM_REG, self.count, r) if self.count else ()
            self.modules = [{k: v[i] for k, v in data.items()} for i in range(self.count)]
            self.setup(s[2])
        except BaseException:
            os.close(self.fd); raise

    def close(self): os.close(self.fd)

    def command(self, code, reply_words, arg=None):
        tx = struct.pack('=HH', code, 0) if arg is None else struct.pack('=HHH', code, 1, arg)
        n = 6 + 2 * reply_words
        t, r = ctypes.create_string_buffer(tx, len(tx)), ctypes.create_string_buffer(n)
        e, st = ctypes.create_string_buffer(1), ctypes.create_string_buffer(1)
        fcntl.ioctl(self.fd, CMD, struct.pack('=7I', ctypes.addressof(t), ctypes.addressof(r),
                    len(tx), n, ctypes.addressof(e), ctypes.addressof(st), 5000))
        w = struct.unpack(f'={n // 2}H', r.raw)
        if w[1] & 0xff: raise KBusError(f'command {code:#x}: error {w[1] & 0xff}')
        return w[3:]

    def status(self):
        """modules, frame bytes, output bit offset, multiplex cycles, ?, then four error words"""
        return self.command(STATUS, 9)

    def exchange(self):
        """One bus cycle: send the output frame, receive the input frame."""
        n = len(self.tx)
        if n:
            t, r = ctypes.create_string_buffer(bytes(self.tx), n), ctypes.create_string_buffer(n)
            e, st = ctypes.create_string_buffer(1), ctypes.create_string_buffer(1)
            fcntl.ioctl(self.fd, DATA, struct.pack('=6I', ctypes.addressof(t), ctypes.addressof(r), n,
                        ctypes.addressof(e), ctypes.addressof(st), 1500))
            self.rx = r.raw
        return self.rx

    def hold(self, seconds, period=0.01):
        end = time.monotonic() + seconds; n = 0
        while time.monotonic() < end: self.exchange(); n += 1; time.sleep(period)
        return n
