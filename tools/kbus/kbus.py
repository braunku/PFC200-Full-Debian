"""KBUS access through /dev/kbus0, no WAGO software needed."""
import ctypes, fcntl, os, struct, time

DATA, CMD = 0x40184b01, 0x401c4b02
STATUS, TERM_BITS, TERM_KIND = 0xb0, 0xc2, 0xc3

class KBusError(OSError): pass

class KBus:
    def __init__(self, dev='/dev/kbus0'):
        self.fd = os.open(dev, os.O_RDWR)
        os.write(self.fd, struct.pack('=I', 1))          # ready interrupt on
        s = self.status()
        self.count, self.size, self.mux = s[0], s[1], s[3]
        self.out = bytearray(self.size)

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

    def status(self): return self.command(STATUS, 9)

    def modules(self):
        return list(zip(self.command(TERM_BITS, self.count), self.command(TERM_KIND, self.count)))

    def exchange(self):
        """One bus cycle: send the output image, return the input image."""
        n = self.size * self.mux
        t, r = ctypes.create_string_buffer(bytes(self.out) * self.mux, n), ctypes.create_string_buffer(n)
        e, st = ctypes.create_string_buffer(1), ctypes.create_string_buffer(1)
        fcntl.ioctl(self.fd, DATA, struct.pack('=6I', ctypes.addressof(t), ctypes.addressof(r), n,
                    ctypes.addressof(e), ctypes.addressof(st), 1500))
        return r.raw

    def hold(self, seconds, period=0.01):
        end = time.monotonic() + seconds; n = 0
        while time.monotonic() < end:
            r = self.exchange(); n += 1; time.sleep(period)
        return n, r
