"""Modbus TCP and RTU client for the test page."""
import asyncio, fcntl, os, select, struct, termios, time

SERIAL = '/dev/ttyS1'
BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
EXCEPTIONS = {1: 'illegal function', 2: 'illegal data address', 3: 'illegal data value', 4: 'device failure',
              5: 'acknowledge', 6: 'device busy', 8: 'memory parity error', 10: 'gateway path unavailable', 11: 'gateway target did not answer'}


def serial_present():
    """True when the controller has the RS-232/485 connector: the port exists and has a real UART behind it."""
    try: return os.path.exists(SERIAL) and int(open('/sys/class/tty/ttyS1/type').read()) != 0
    except (OSError, ValueError): return False


def number(q, key, lo, hi, default=None):
    v = q.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi: raise ValueError(f'{key} must be a whole number from {lo} to {hi}')
    return v


def build(q):
    """Request PDU from the form fields."""
    fc = number(q, 'fc', 1, 127); values = q.get('values') or []
    if not isinstance(values, list): raise ValueError('values must be a list')
    a = lambda k='addr': number(q, k, 0, 0xffff)
    def regs(limit):
        if not 1 <= len(values) <= limit: raise ValueError(f'give 1 to {limit} values')
        return b''.join(struct.pack('>H', number({'value': v}, 'value', -32768, 65535) & 0xffff) for v in values)
    if fc in (1, 2): return struct.pack('>BHH', fc, a(), number(q, 'count', 1, 2000))
    if fc in (3, 4): return struct.pack('>BHH', fc, a(), number(q, 'count', 1, 125))
    if fc == 5: return struct.pack('>BHH', 5, a(), 0xff00 if values[:1] and values[0] else 0)
    if fc == 6: return struct.pack('>BH', 6, a()) + regs(1)
    if fc == 11: return b'\x0b'
    if fc == 15:
        if not 1 <= len(values) <= 1968: raise ValueError('give 1 to 1968 values')
        d = bytearray((len(values) + 7) // 8)
        for i, v in enumerate(values): d[i >> 3] |= bool(v) << (i & 7)
        return struct.pack('>BHHB', 15, a(), len(values), len(d)) + d
    if fc == 16: d = regs(123); return struct.pack('>BHHB', 16, a(), len(values), len(d)) + d
    if fc == 22: return struct.pack('>BHHH', 22, a(), number(q, 'and_mask', 0, 0xffff), number(q, 'or_mask', 0, 0xffff))
    if fc == 23: d = regs(121); return struct.pack('>BHHHHB', 23, a(), number(q, 'count', 1, 125), a('waddr'), len(values), len(d)) + d
    raise ValueError(f'function {fc} is not supported')


def parse(q, pdu):
    """-> fields for the browser. Raises ValueError when the answer does not fit the request."""
    fc = q['fc']
    if pdu[:1] == bytes([fc | 0x80]) and len(pdu) == 2:
        return {'exception': pdu[1], 'exception_text': EXCEPTIONS.get(pdu[1], 'unknown')}
    if pdu[:1] != bytes([fc]): raise ValueError('the answer has a different function code')
    if fc in (1, 2, 3, 4, 23):
        d = pdu[2:]; want = (q['count'] + 7) // 8 if fc < 3 else q['count'] * 2
        if len(pdu) < 2 or pdu[1] != want or len(d) != want: raise ValueError('the answer has the wrong length')
        if fc < 3: return {'bits': [d[i >> 3] >> (i & 7) & 1 for i in range(q['count'])]}
        return {'words': list(struct.unpack(f'>{len(d) // 2}H', d))}
    if fc == 11 and len(pdu) == 5: return dict(zip(('status', 'events'), struct.unpack('>HH', pdu[1:])))
    return {'done': True}


class Tcp:
    """Keeps connections open between polls; one request at a time per target."""
    def __init__(self): self.open, self.tid = {}, 0

    async def request(self, q, pdu):
        host = str(q.get('host') or '').strip(); port = number(q, 'port', 1, 65535, 502); unit = number(q, 'unit', 0, 255, 1)
        if not host or len(host) > 253 or any(c.isspace() or ord(c) < 33 for c in host): raise ValueError('enter a host name or IP address')
        timeout = number(q, 'timeout', 50, 30000, 1000) / 1000; key = (host, port)
        for k, c in list(self.open.items()):
            if k != key and not c[2].locked() and time.monotonic() - c[3] > 30: self.open.pop(k)[1].close()
        fresh = key not in self.open
        if fresh:
            try: r, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
            except asyncio.TimeoutError: raise ValueError(f'no connection to {host} within {timeout:g} s') from None
            except OSError as e: raise ValueError(f'no connection to {host} port {port}: ' + (os.strerror(e.errno).lower() if e.errno and e.errno > 0 else 'unknown host')) from None
            if key in self.open: w.close()
            else: self.open[key] = [r, w, asyncio.Lock(), 0]
        c = self.open[key]; again = False
        async with c[2]:
            sent = self.tid = self.tid % 0xffff + 1; c[3] = time.monotonic()
            tx = struct.pack('>HHHB', sent, 0, len(pdu) + 1, unit) + pdu; t = time.monotonic()
            async def talk():
                c[1].write(tx); await c[1].drain()
                h = await c[0].readexactly(7); tid, proto, n, _ = struct.unpack('>HHHB', h)
                if proto or not 2 <= n <= 254: raise ValueError('this is not a Modbus TCP answer')
                if tid != sent: raise ValueError('the answer has a different transaction number')
                return h + await c[0].readexactly(n - 1)
            try: rx = await asyncio.wait_for(talk(), timeout)
            except BaseException as e:
                c[1].close(); self.open.pop(key, None)
                if isinstance(e, (asyncio.IncompleteReadError, ConnectionError)):
                    if fresh: raise ValueError('the device closed the connection') from None
                    again = True
                elif isinstance(e, asyncio.TimeoutError): raise ValueError(f'no answer within {timeout:g} s') from None
                else: raise
        if again: return await self.request(q, pdu)       # the idle connection had been closed
        return tx, rx, rx[7:], time.monotonic() - t


def crc(d):
    c = 0xffff
    for b in d:
        c ^= b
        for _ in range(8): c = c >> 1 ^ 0xa001 if c & 1 else c >> 1
    return struct.pack('<H', c)


def expected(rx):
    """Length of an RTU answer as far as the received bytes tell."""
    if len(rx) < 3: return 5
    if rx[1] & 0x80: return 5
    if rx[1] in (1, 2, 3, 4, 23): return 5 + rx[2]
    return 10 if rx[1] == 22 else 8


def rtu(q, pdu, patience=0):
    """Blocking; the caller makes sure that only one request runs. patience: seconds to wait for another program at the port"""
    if not serial_present(): raise ValueError('this controller has no serial port')
    unit = number(q, 'unit', 0, 247, 1); baud = number(q, 'baud', 1200, 115200, 9600); timeout = number(q, 'timeout', 50, 30000, 1000) / 1000
    parity, stop = q.get('parity', 'E'), number(q, 'stop', 1, 2, 1)
    if baud not in BAUDS or parity not in ('N', 'E', 'O'): raise ValueError('unknown serial setting')
    fd = os.open(SERIAL, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        give_up = time.monotonic() + patience
        while True:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except BlockingIOError:
                if time.monotonic() >= give_up: raise ValueError('the serial port is in use, perhaps by the Modbus RTU server') from None
                time.sleep(0.02)
        s = getattr(termios, f'B{baud}'); c = termios.CS8 | termios.CREAD | termios.CLOCAL
        if parity != 'N': c |= termios.PARENB | (termios.PARODD if parity == 'O' else 0)
        if stop == 2: c |= termios.CSTOPB
        cc = [0] * 32; termios.tcsetattr(fd, termios.TCSANOW, [0, 0, c, 0, s, s, cc])
        gap = max(0.002, 3.5 * 11 / baud); time.sleep(gap); termios.tcflush(fd, termios.TCIOFLUSH)
        tx = bytes([unit]) + pdu; tx += crc(tx); t = time.monotonic(); os.write(fd, tx); termios.tcdrain(fd)
        if unit == 0: return tx, b'', b'', time.monotonic() - t
        rx = b''; end = time.monotonic() + timeout
        while len(rx) < expected(rx):
            # after the first byte a longer pause ends the answer; the UART hands bytes over in blocks
            wait = end - time.monotonic() if not rx else gap + 0.05
            if wait <= 0 or not select.select([fd], [], [], wait)[0]: break
            rx += os.read(fd, 256)
        ms = time.monotonic() - t
    finally: os.close(fd)
    if not rx: raise ValueError(f'no answer within {timeout:g} s')
    if len(rx) < 5 or crc(rx[:-2]) != rx[-2:]: raise ValueError(f'damaged answer: {rx.hex(" ")}')
    if rx[0] != unit: raise ValueError(f'answer from address {rx[0]} instead of {unit}')
    return tx, rx, rx[1:-2], ms
