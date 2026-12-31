"""EtherNet/IP: the messages, an I/O adapter (used by pfc200-iod) and a small scanner (used by the web page).

Written from the public descriptions of CIP and EtherNet/IP. Not certified by ODVA. The numbers of the assembly
instances are those of the WAGO 750-341 manual, chapter "Assembly (04 hex)"."""
import asyncio, ipaddress, os, random, re, socket, struct, subprocess, time

PORT, IO_PORT = 44818, 2222
VENDOR, DEVICE_TYPE, PRODUCT, REVISION, NAME = 0xffff, 12, 8212, (1, 1), 'PFC200 Full Debian I/O'     # 0xffff: not a registered vendor
CONFIG, INPUT_ONLY, LISTEN_ONLY, MIN_RPI = 100, 198, 199, 5000
#            out/in, analog, digital, status byte
ASSEMBLIES = {101: ('out', 1, 1, 0), 102: ('out', 0, 1, 0), 103: ('out', 1, 0, 0),
              104: ('in', 1, 1, 1), 105: ('in', 0, 1, 1), 106: ('in', 1, 0, 1), 107: ('in', 1, 1, 0), 108: ('in', 0, 1, 0), 109: ('in', 1, 0, 0)}
STATUS_TEXT = {1: 'connection refused', 2: 'no resources', 3: 'wrong value', 4: 'damaged path', 5: 'no such object or instance', 8: 'service not supported', 9: 'wrong attribute value',
               0x0c: 'not possible in this state', 0x0e: 'cannot be written', 0x0f: 'not allowed', 0x10: 'not possible in this state', 0x13: 'not enough data', 0x14: 'attribute not supported', 0x15: 'too much data', 0x16: 'no such object', 0x20: 'wrong parameter'}
OPEN_TEXT = {0x100: 'connection already exists', 0x103: 'transport class not supported', 0x106: 'another scanner already controls the outputs', 0x107: 'connection not found', 0x108: 'connection type not supported', 0x109: 'wrong connection size', 0x110: 'the adapter is not configured',
             0x111: 'this RPI is not possible', 0x113: 'no more connections possible', 0x114: 'wrong vendor or product', 0x115: 'wrong device type', 0x116: 'wrong revision', 0x117: 'wrong assembly instance', 0x118: 'wrong configuration instance', 0x119: 'listen only needs another connection first',
             0x127: 'wrong size of the output data', 0x128: 'wrong size of the input data', 0x129: 'wrong configuration instance', 0x12a: 'wrong output instance', 0x12b: 'wrong input instance', 0x203: 'timed out', 0x204: 'no answer', 0x315: 'wrong connection path'}


class CipError(Exception):
    def __init__(self, status, *ext): self.status, self.ext = status, ext
    def __str__(self):
        if self.status == 1 and self.ext: return OPEN_TEXT.get(self.ext[0], 'connection refused') + f' (0x{self.ext[0]:04x})'
        return STATUS_TEXT.get(self.status, 'error') + f' (status 0x{self.status:02x})'

# --- encapsulation and common packet format
def encap(cmd, data=b'', session=0, status=0, context=bytes(8)): return struct.pack('<HHII8sI', cmd, len(data), session, status, context, 0) + data
def items(*l): return struct.pack('<H', len(l)) + b''.join(struct.pack('<HH', t, len(d)) + d for t, d in l)
def parse_items(d):
    n, r, p = struct.unpack_from('<H', d)[0], [], 2
    for _ in range(n):
        t, l = struct.unpack_from('<HH', d, p); p += 4
        if p + l > len(d): raise ValueError('short packet')
        r.append((t, d[p:p + l])); p += l
    return r
async def read_message(rd):
    h = await rd.readexactly(24); cmd, n, session, status, context, _ = struct.unpack('<HHII8sI', h)
    return cmd, session, status, context, await rd.readexactly(n)
def sockaddr(ip, port): return struct.pack('>HH4s8x', 2, port, ipaddress.IPv4Address(ip).packed)
def parse_sockaddr(d): f, port, ip = struct.unpack_from('>HH4s', d); return str(ipaddress.IPv4Address(ip)), port

def logical(kind, v): return bytes([kind, v]) if v < 256 else struct.pack('<BBH', kind | 1, 0, v)
def path(cls, inst, attr=None): return logical(0x20, cls) + logical(0x24, inst) + (logical(0x30, attr) if attr is not None else b'')
def parse_path(p):
    """-> {'class', 'instance', 'attribute', 'points': [...], 'key': (...), 'data': bytes}"""
    r, i = {'points': []}, 0
    try:
        while i < len(p):
            s = p[i]
            if s == 0x34:
                if p[i + 1] != 4: raise CipError(4)
                r['key'] = struct.unpack_from('<HHHBB', p, i + 2); i += 10
            elif s >> 5 == 1:
                kind, size = s >> 2 & 7, s & 3
                if size == 0: v = p[i + 1]; i += 2
                elif size == 1: v = struct.unpack_from('<H', p, i + 2)[0]; i += 4
                elif size == 2: v = struct.unpack_from('<I', p, i + 2)[0]; i += 6
                else: raise CipError(4)
                if kind == 3: r['points'].append(v)
                else: r[{0: 'class', 1: 'instance', 2: 'member', 4: 'attribute'}.get(kind, 'other')] = v
            elif s == 0x80: n = p[i + 1] * 2; r['data'] = p[i + 2:i + 2 + n]; i += 2 + n
            elif s >> 5 == 2: i += 2 if s != 0x50 else 2 + p[i + 1] * 2       # network segment, for example the production inhibit time
            elif s >> 5 == 0: i += 2 if not s & 0x10 else 2 + p[i + 1] + (p[i + 1] & 1)
            else: raise CipError(4)
    except (IndexError, struct.error): raise CipError(4) from None
    return r

def request(service, p, data=b''): return bytes([service, len(p) // 2]) + p + data
def reply(service, data=b'', status=0, ext=()): return struct.pack('<BBBB', service | 0x80, 0, status, len(ext)) + b''.join(struct.pack('<H', e) for e in ext) + data
def parse_reply(d):
    if len(d) < 4 or len(d) < 4 + 2 * d[3]: raise ValueError('short answer')
    if d[2]: raise CipError(d[2], *struct.unpack_from(f'<{d[3]}H', d, 4))
    return d[4 + 2 * d[3]:]

def short_string(s): b = s.encode()[:32]; return bytes([len(b)]) + b
def identity_data(serial, status, name=NAME): return struct.pack('<HHHBBHI', VENDOR, DEVICE_TYPE, PRODUCT, *REVISION, status, serial) + short_string(name)
def parse_identity(d):
    v, t, p, major, minor, st, sn = struct.unpack_from('<HHHBBHI', d); n = d[14]
    return {'vendor': v, 'type': t, 'product': p, 'revision': f'{major}.{minor}', 'status': st, 'serial': f'{sn:08x}', 'name': d[15:15 + n].decode('latin-1')}


# ---------------------------------------------------------------- adapter
class Connection:
    """One I/O connection (class 0/1) or one for messages (class 3)."""


class Adapter(asyncio.DatagramProtocol):
    """node: object with
         image() -> None or (input bytes, first digital input bit, input bits, output bytes, first digital output bit, output bits)
         write(first byte, data, allowed bits) -> None or a reason why not;  clear();  hold: keep outputs on connection loss"""
    def __init__(self, node, port=PORT, io_port=IO_PORT):
        self.node, self.port, self.io_port = node, port, io_port
        self.sessions, self.connections, self.tasks = {}, [], set(); self.closed = False; self.lost = False
        self.error = None; self.serial = 0
        for n in sorted(os.listdir('/sys/class/net')):
            try: a = open(f'/sys/class/net/{n}/address').read().strip().replace(':', '')
            except OSError: continue
            if n != 'lo' and len(a) == 12 and int(a, 16): self.serial = int(a[4:], 16); self.mac = bytes.fromhex(a); break
        else: self.mac = bytes(6)

    async def start(self):
        loop = asyncio.get_running_loop()
        self.server = await asyncio.start_server(self.client, '0.0.0.0', self.port)
        self.udp = self.io = None
        try:
            self.udp, _ = await loop.create_datagram_endpoint(lambda: Discovery(self), ('0.0.0.0', self.port), allow_broadcast=True)
            self.io, _ = await loop.create_datagram_endpoint(lambda: self, ('0.0.0.0', self.io_port))
        except OSError: self.close(); raise
        self.watch = asyncio.create_task(self.timeouts())
        s = self.io.get_extra_info('socket'); s.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, 47 << 2)      # scheduled priority, as ODVA recommends

    def close(self):
        self.closed = True; self.server.close()
        for c in list(self.connections): self.drop(c, 'adapter switched off')
        for w in list(self.sessions.values()): w.close()
        for t in (self.udp, self.io):
            if t: t.close()
        if hasattr(self, 'watch'): self.watch.cancel()

    # --- process data
    def sizes(self):
        """Bytes in each assembly at the moment"""
        i = self.node.image(); r = {CONFIG: 0, INPUT_ONLY: 0, LISTEN_ONLY: 0}
        for n, (side, analog, digital, status) in ASSEMBLIES.items():
            if not i: r[n] = status; continue
            _, first, bits = i[:3] if side == 'in' else i[3:]
            r[n] = status + (first // 8 if analog else 0) + ((bits - first + 7) // 8 if digital else 0)
        return r
    def produce(self, n):
        side, analog, digital, status = ASSEMBLIES[n]; i = self.node.image()
        if not i: return b'\x01' if status else b''
        data, first, bits = i[:3] if side == 'in' else i[3:]
        return bytes(status) + bytes(data[0 if analog else first // 8:(bits + 7) // 8 if digital else first // 8])
    def consume(self, n, data):
        """Write an output assembly. Reason why not, or None"""
        _, analog, digital, _ = ASSEMBLIES[n]; i = self.node.image()
        if not i: return 'the module bus is not running'
        first, bits = i[4], i[5]
        return self.node.write(0 if analog else first // 8, data, bits if digital else first)

    def owner(self): return next((c for c in self.connections if c.kind == 'owner'), None)
    def led(self):
        """(module status, network status) as on other EtherNet/IP devices: colour numbers of pfc200panel"""
        return (1, 1) if any(c.cls == 1 for c in self.connections) else (1, 6 if self.lost else 5)

    # --- explicit messages by TCP
    async def client(self, rd, wr):
        session = 0; peer, local = wr.get_extra_info('peername')[0], wr.get_extra_info('sockname')[0]
        if len(self.sessions) >= 30: wr.close(); return
        try:
            while not self.closed:
                cmd, s, _, context, d = await asyncio.wait_for(read_message(rd), 300)
                status, answer = 0, b''
                if cmd == 0: continue
                if cmd == 0x65:
                    if session: status = 1
                    elif len(d) < 4 or struct.unpack_from('<H', d)[0] != 1: status, answer = 0x69, struct.pack('<HH', 1, 0)
                    else: session = s = random.getrandbits(31) | 1; self.sessions[session] = wr; answer = struct.pack('<HH', 1, 0)
                elif cmd == 0x66: break
                elif cmd in (4, 0x63, 0x64): answer = self.listing(cmd, local)
                elif cmd in (0x6f, 0x70):
                    if not session or s != session: status = 0x64
                    else:
                        try: answer = self.message(cmd, d, peer, local)
                        except (ValueError, struct.error, IndexError): status = 3
                        if answer is None: continue
                else: status = 1
                wr.write(encap(cmd, answer, s, status, context)); await wr.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError): pass
        finally:
            self.sessions.pop(session, None); wr.close()
            for c in [c for c in self.connections if c.cls == 3 and c.session == session]: self.drop(c, 'session closed')

    def listing(self, cmd, local):
        if cmd == 4: return items((0x100, struct.pack('<HH16s', 1, 0x120, b'Communications')))
        if cmd == 0x64: return items()
        return items((0x0c, struct.pack('<H', 1) + sockaddr(local, self.port) + identity_data(self.serial, self.device_status()) + b'\x03'))
    def device_status(self): return 0x0061 if self.owner() else 0x0060 if self.connections else 0x0030

    def message(self, cmd, d, peer, local):
        l = parse_items(d[6:]); by = dict(l)
        if cmd == 0x6f:
            if 0xb2 not in by: raise ValueError('no data')
            extra = []; a = self.cip(by[0xb2], peer, local, by, extra, session=struct.unpack_from('<I', d)[0])
            return d[:6] + items((0, b''), (0xb2, a), *extra)
        cid = struct.unpack('<I', by[0xa1])[0]; m = by[0xb1]
        c = next((c for c in self.connections if c.cls == 3 and c.ot_id == cid and c.peer == peer), None)
        if not c: return None
        c.seen = time.monotonic(); seq = m[:2]
        if c.last_seq != seq: c.last_seq, c.answer = seq, self.cip(m[2:], peer, local, {}, [])     # a repeated message gets the same answer, but works only once
        return d[:6] + items((0xa1, struct.pack('<I', c.to_id)), (0xb1, seq + c.answer))

    def cip(self, m, peer, local, by, extra, session=0):
        service = m[0] if m else 0
        try:
            n = m[1] * 2; p, data = m[2:2 + n], m[2 + n:]
            if len(p) < n: raise CipError(4)
            o = parse_path(p); cls, inst = o.get('class'), o.get('instance', 0)
            if cls == 6 and service == 0x52:            # unconnected send: unwrap it, the route ends here
                size = struct.unpack_from('<H', data, 2)[0]; return self.cip(data[4:4 + size], peer, local, by, extra)
            if cls == 6 and service in (0x54, 0x5b): return reply(service, self.forward_open(data, service == 0x5b, peer, local, by, extra, session))
            if cls == 6 and service == 0x4e: return reply(service, self.forward_close(data))
            return reply(service, self.object(service, cls, inst, o.get('attribute'), data, local))
        except CipError as e: return reply(service, getattr(e, 'data', b''), e.status, e.ext)
        except (struct.error, IndexError): return reply(service, b'', 0x13)

    def object(self, service, cls, inst, attr, data, local):
        if cls == 4 and inst: return self.assembly(service, inst, attr, data)
        a = self.attributes(cls, inst, local)
        if a is None: raise CipError(5)
        if service == 0x0e:
            if attr not in a: raise CipError(0x14)
            return a[attr]
        if service == 1 and cls in (1, 0xf5, 0xf6): return b''.join(a[k] for k in sorted(a))
        if service == 1 and not inst: return b''.join(a[k] for k in sorted(a))
        raise CipError(0x0e if service == 0x10 and attr in a else 8)

    def attributes(self, cls, inst, local):
        H = lambda v: struct.pack('<H', v)
        if not inst: return {1: H(2 if cls == 4 else 1), 2: H(LISTEN_ONLY if cls == 4 else 1), 3: H(12 if cls == 4 else 1)} if cls in (1, 2, 4, 6, 0xf5, 0xf6) else None
        if inst != 1: return None
        if cls == 1: return {1: H(VENDOR), 2: H(DEVICE_TYPE), 3: H(PRODUCT), 4: bytes(REVISION), 5: H(self.device_status()), 6: struct.pack('<I', self.serial), 7: short_string(NAME)}
        if cls == 2: return {1: struct.pack('<7H', 6, 1, 2, 4, 6, 0xf5, 0xf6)}
        if cls == 6: return {}
        if cls == 0xf5:
            ip, mask = network(local); name = socket.gethostname().encode()[:64]; rev = lambda x: ipaddress.IPv4Address(x).packed[::-1]
            return {1: struct.pack('<I', 1), 2: struct.pack('<I', 4), 3: struct.pack('<I', 2), 4: H(2) + b'\x20\xf6\x24\x01', 5: rev(ip) + rev(mask) + bytes(12) + H(0), 6: H(len(name)) + name + (b'\0' if len(name) & 1 else b'')}
        if cls == 0xf6: return {1: struct.pack('<I', 100), 2: struct.pack('<I', 0x0f), 3: self.mac}
        return None

    def assembly(self, service, n, attr, data):
        if n not in ASSEMBLIES and n not in (CONFIG, INPUT_ONLY, LISTEN_ONLY): raise CipError(5)
        if attr == 4 and service == 0x0e: return struct.pack('<H', self.sizes()[n])
        if attr != 3: raise CipError(0x14)
        if service == 0x0e: return self.produce(n) if n in ASSEMBLIES else b''
        if service != 0x10: raise CipError(8)
        if n not in ASSEMBLIES or ASSEMBLIES[n][0] != 'out': raise CipError(0x0e)
        size = self.sizes()[n]
        if len(data) != size: raise CipError(0x13 if len(data) < size else 0x15)
        if self.owner() or self.consume(n, data): raise CipError(0x0c)          # an I/O connection or somebody else controls the outputs
        return b''

    # --- I/O connections
    def forward_open(self, d, large, peer, local, by, extra, session):
        f = '<BBIIHHIB3xIIIIBB' if large else '<BBIIHHIB3xIHIHBB'; size = struct.calcsize(f)
        _, _, ot_id, to_id, serial, vendor, oserial, mult, ot_rpi, ot_par, to_rpi, to_par, transport, n = struct.unpack_from(f, d)
        p = d[size:size + n * 2]; k = (serial, vendor, oserial); shift, mask = (29, 0xffff) if large else (13, 0x1ff)
        fail = lambda *ext: self.refuse(k, *ext)
        ot_type, to_type, ot_size, to_size = ot_par >> shift & 3, to_par >> shift & 3, ot_par & mask, to_par & mask
        if len(p) < n * 2: raise CipError(4)
        o = parse_path(p); pts = o['points']; cls = transport & 15
        if any(c.key == k for c in self.connections): raise fail(0x100)
        if len(self.connections) >= 16: raise fail(0x113)
        if 'key' in o:
            v, t, pr, major, minor = o['key']; compatible, major = major & 0x80, major & 0x7f
            if v and v != VENDOR or pr and pr != PRODUCT: raise fail(0x114)
            if t and t != DEVICE_TYPE: raise fail(0x115)
            if major and (major != REVISION[0] or (minor > REVISION[1] if compatible else minor and minor != REVISION[1])): raise fail(0x116)
        if mult > 7: raise CipError(0x20)
        c = Connection(); now = time.monotonic()
        c.key, c.peer, c.cls, c.session, c.seen, c.since, c.received, c.sent, c.count, c.last_seq, c.idle, c.refused = k, peer, cls, session, now, time.time(), 0, 0, None, None, False, None
        c.to_task = None; c.ot_rpi, c.to_rpi = ot_rpi, to_rpi; c.timeout = max(ot_rpi, 1000) / 1e6 * (4 << mult); c.first = True
        c.ot_id, c.to_id = random.getrandbits(32) | 1, to_id; c.local = local; c.mcast = None
        if cls == 3:
            if o.get('class') != 2: raise fail(0x315)
            c.kind = 'messages'; c.answer = b''; c.output = c.input = None; self.connections.append(c)
            return self.opened(c)
        if cls not in (0, 1): raise fail(0x103)
        if o.get('class') != 4 or len(pts) not in (1, 2): raise fail(0x117)
        if len(pts) == 1: pts = [pts[0], None] if to_type == 0 else [INPUT_ONLY, pts[0]]
        c.output, c.input = pts; sizes = self.sizes(); seq = 2 if cls == 1 else 0
        if o.get('data', b'').strip(b'\0'): raise fail(0x118)
        if c.output in (INPUT_ONLY, LISTEN_ONLY): c.kind = 'input only' if c.output == INPUT_ONLY else 'listen only'
        elif c.output in ASSEMBLIES and ASSEMBLIES[c.output][0] == 'out': c.kind = 'owner'
        else: raise fail(0x12a)
        if c.input is not None and (c.input not in ASSEMBLIES or ASSEMBLIES[c.input][0] != 'in'): raise fail(0x12b)
        if not ot_type or c.input is not None and not to_type: raise fail(0x108)
        if min(ot_rpi, to_rpi if c.input else ot_rpi) < MIN_RPI: raise fail(0x111)
        # Output data may start with the 32 bit run/idle header. Scanners that count in words or double words round up.
        want, have = sizes[c.output], ot_size - seq; fits = lambda x: x in (want, want + 1 & ~1, want + 3 & ~3)
        if fits(have - 4) and not (have == want): c.header = True
        elif fits(have) or not want and ot_size == 0: c.header = False
        else: raise fail(0x127, want + 4 + seq)
        c.ot_data = want
        if c.input is not None:
            c.to_data = to_size - seq; w = sizes[c.input]
            if c.to_data not in (w, w + 1 & ~1, w + 3 & ~3): raise fail(0x128, w + seq)
        if c.kind == 'owner':
            if self.owner(): raise fail(0x106)
        elif c.kind == 'listen only' and not any(x.kind in ('owner', 'input only') and x.mcast and x.input == c.input for x in self.connections): raise fail(0x119)
        if c.input is not None:
            c.dest = (peer, IO_PORT)
            if 0x8001 in by: c.dest = (peer, parse_sockaddr(by[0x8001])[1] or IO_PORT)
            if to_type == 1:
                same = next((x for x in self.connections if x.mcast and x.input == c.input and x.to_data == c.to_data), None)
                if same: c.to_id, c.to_rpi, c.mcast, c.dest = same.to_id, same.to_rpi, same.mcast, same.dest
                else: c.to_id = random.getrandbits(32) | 1; c.mcast = multicast(local); c.dest = (c.mcast, IO_PORT)
                extra.append((0x8001, sockaddr(*c.dest)))
        extra.insert(0, (0x8000, sockaddr('0.0.0.0', self.io_port)))
        self.connections.append(c); self.lost = False
        if c.input is not None and not (c.mcast and same): self.produce_for(c)
        print(f'ethernet/ip: {peer} connected, {c.kind}, output {c.output}, input {c.input}, {c.to_rpi / 1000:g} ms', flush=True)
        return self.opened(c)

    def opened(self, c): return struct.pack('<IIHHIIIBB', c.ot_id, c.to_id, *c.key, c.ot_rpi, c.to_rpi, 0, 0)
    @staticmethod
    def refuse(k, *ext): e = CipError(1, *ext); e.data = struct.pack('<HHIBB', *k, 0, 0); return e
    def forward_close(self, d):
        _, _, *k = struct.unpack_from('<BBHHI', d); k = tuple(k); c = next((c for c in self.connections if c.key == k), None)
        if not c: raise self.refuse(k, 0x107)
        self.drop(c, 'closed by the scanner'); return struct.pack('<HHIBB', *k, 0, 0)

    def drop(self, c, why):
        if c not in self.connections: return
        self.connections.remove(c)
        if c.to_task: c.to_task.cancel()
        if c.mcast and c.to_task:                       # others listen to this multicast: the next one goes on sending
            for x in self.connections:
                if x.mcast and x.to_id == c.to_id: self.produce_for(x, c.count); break
        if c.kind == 'owner' and not (self.node.hold and why == 'timed out'): self.node.clear()
        for x in [x for x in self.connections if x.kind == 'listen only']:
            if not any(y.kind in ('owner', 'input only') and y.mcast and y.input == x.input for y in self.connections): self.drop(x, 'nothing left to listen to')
        if c.cls != 3: print(f'ethernet/ip: {c.peer} disconnected: {why}', flush=True)

    def produce_for(self, c, count=None): c.count = count or 0; c.to_task = asyncio.create_task(self.producer(c))
    async def producer(self, c):
        s = self.io.get_extra_info('socket'); due = time.monotonic(); seq = 0; last = None
        while True:
            data = self.produce(c.input)[:c.to_data].ljust(c.to_data, b'\0')
            if data != last: seq = seq + 1 & 0xffff; last = data        # class 1: the number tells whether the data is new
            c.count = c.count + 1 & 0xffffffff
            m = items((0x8002, struct.pack('<II', c.to_id, c.count)), (0xb1, (struct.pack('<H', seq) if c.cls else b'') + data))
            if c.mcast:
                try: s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(c.local))
                except OSError: pass
            self.io.sendto(m, c.dest); c.sent += 1
            due = max(due + c.to_rpi / 1e6, time.monotonic() - 0.05); await asyncio.sleep(max(0, due - time.monotonic()))

    def datagram_received(self, d, addr):
        try: (t, a), (t2, m) = parse_items(d)[:2]; cid, count = struct.unpack('<II', a)
        except (ValueError, struct.error): return
        c = next((c for c in self.connections if c.ot_id == cid and c.cls != 3 and c.peer == addr[0]), None)
        if not c or t != 0x8002 or t2 != 0xb1: return
        if not c.first and (count - c.ot_count & 0xffffffff) - 1 >= 1 << 31: return           # old or repeated packet
        c.first, c.ot_count, c.seen = False, count, time.monotonic(); c.received += 1
        if c.kind != 'owner': return
        if c.cls: m = m[2:]
        run = True
        if c.header:
            if len(m) < 4: return
            run = bool(m[0] & 1); m = m[4:]
        if len(m) < c.ot_data: return
        if run:
            # written every time, not only on change: somebody else may have had the outputs meanwhile
            c.refused = self.consume(c.output, m[:c.ot_data])
        elif not c.idle: self.node.clear()
        c.idle = not run

    async def timeouts(self):
        while True:
            await asyncio.sleep(0.01 if any(c.cls != 3 for c in self.connections) else 0.2); now = time.monotonic()
            for c in list(self.connections):
                if now - c.seen > (max(10, c.timeout) if c.first else c.timeout): self.lost = c.cls != 3 or self.lost; self.drop(c, 'timed out')

    def status(self):
        return {'sizes': self.sizes(), 'sessions': len(self.sessions), 'connections': [{'peer': c.peer, 'kind': c.kind, 'output': c.output, 'input': c.input, 'rpi_ms': c.to_rpi / 1000, 'since': c.since,
                'received': c.received, 'sent': c.sent, 'multicast': c.mcast, 'idle': c.idle, 'refused': c.refused} for c in self.connections]}


class Discovery(asyncio.DatagramProtocol):
    def __init__(self, adapter): self.a = adapter
    def connection_made(self, t): self.t = t
    def datagram_received(self, d, addr):
        if len(d) < 24: return
        cmd, _, _, _, context, _ = struct.unpack_from('<HHII8sI', d)
        if cmd in (4, 0x63, 0x64): self.t.sendto(encap(cmd, self.a.listing(cmd, local_address(addr[0])), context=context), addr)


def local_address(peer):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try: s.connect((peer, 9)); return s.getsockname()[0]
        except OSError: return '0.0.0.0'
def network(ip):
    m = re.search(rf'inet {re.escape(ip)}/(\d+)', subprocess.run(['ip', '-4', 'addr'], capture_output=True, text=True).stdout)
    return ip, str(ipaddress.IPv4Network(f'0.0.0.0/{m[1] if m else 24}').netmask)
def multicast(ip):
    """Address by the rule of the EtherNet/IP specification: from the host part of our own address"""
    ip, mask = network(ip); host = int(ipaddress.IPv4Address(ip)) & ~int(ipaddress.IPv4Address(mask)) & 0xffffffff
    return str(ipaddress.IPv4Address(int(ipaddress.IPv4Address('239.192.1.0')) + ((host - 1 & 0x3ff) << 5)))


# ---------------------------------------------------------------- scanner
async def discover(target='255.255.255.255', wait=1.5):
    """Devices that answer ListIdentity"""
    found = {}
    class P(asyncio.DatagramProtocol):
        def datagram_received(self, d, addr):
            try:
                for t, i in parse_items(d[24:]):
                    if t == 0x0c: found[addr[0]] = {'address': addr[0], **parse_identity(i[18:])}
            except (ValueError, struct.error, IndexError): pass
    t, _ = await asyncio.get_running_loop().create_datagram_endpoint(P, ('0.0.0.0', 0), allow_broadcast=True)
    try:
        for _ in range(2): t.sendto(encap(0x63), (target, PORT)); await asyncio.sleep(wait / 2)
    finally: t.close()
    return sorted(found.values(), key=lambda d: ipaddress.IPv4Address(d['address']))


class Scanner(asyncio.DatagramProtocol):
    """One device: messages, and one I/O connection."""
    def __init__(self, host, port=PORT): self.host, self.port, self.io, self.lock, self.session, self.open = host, port, None, asyncio.Lock(), 0, None
    async def connect(self):
        self.rd, self.wr = await asyncio.wait_for(asyncio.open_connection(self.host, self.port, family=socket.AF_INET), 5); self.ip = self.wr.get_extra_info('peername')[0]
        cmd, self.session, status, _, _ = await self.exchange(0x65, struct.pack('<HH', 1, 0))
        if status: raise ValueError('the device refused the session')
    async def exchange(self, cmd, data=b''):
        async with self.lock:
            self.wr.write(encap(cmd, data, self.session)); return await asyncio.wait_for(read_message(self.rd), 5)
    async def message(self, service, p, data=b'', extra=()):
        _, _, status, _, d = await self.exchange(0x6f, struct.pack('<IH', 0, 5) + items((0, b''), (0xb2, request(service, p, data)), *extra))
        if status: raise ValueError(f'the device answered with error 0x{status:02x}')
        l = parse_items(d[6:]); self.extra = l[2:]; return parse_reply(l[1][1])
    async def get(self, cls, inst, attr): return await self.message(0x0e, path(cls, inst, attr))

    async def identity(self): return parse_identity(await self.message(1, path(1, 1)))
    async def size(self, inst):
        """Size of an assembly, or None if it does not exist"""
        for attr in (4, 3):
            try: d = await self.get(4, inst, attr); return struct.unpack('<H', d)[0] if attr == 4 else len(d)
            except (CipError, struct.error): pass
    KNOWN = (*ASSEMBLIES, INPUT_ONLY, LISTEN_ONLY, 100, 110, 111, 112, 113, 120, 130, 150, 151, 152)
    async def auto(self, want='all', status=True, inputs_only=False):
        """Ask the device for its assemblies and choose. want: all, digital or analog"""
        sizes = {n: s for n in self.KNOWN if (s := await self.size(n)) is not None}; r = {'identity': await self.identity(), 'sizes': sizes}
        if all(n in sizes for n in (101, 104, 107)):        # numbered like a WAGO coupler
            i = {'all': 0, 'digital': 1, 'analog': 2}[want]; r.update(layout='wago', output=INPUT_ONLY if inputs_only else 101 + i, input=(104 if status else 107) + i, config=CONFIG)
        elif 100 in sizes and 150 in sizes: r.update(layout='opener', output=150, input=100, config=151)
        else: r.update(layout='unknown'); return r
        r.update(output_size=sizes.get(r['output'], 0), input_size=sizes.get(r['input'], 0)); return r

    def connection_made(self, t): self.udp = t
    async def open_io(self, output, output_size, inp, input_size, config=CONFIG, rpi_ms=20, header=True, multicast_in=False, heartbeat=False):
        """Forward Open and start the exchange. Sizes in bytes without header and sequence number"""
        if self.open: raise ValueError('already connected')
        loop = asyncio.get_running_loop(); port = IO_PORT
        try: t, _ = await loop.create_datagram_endpoint(lambda: self, ('0.0.0.0', port))
        except OSError:         # our own adapter has the usual port: ask the device to send to another one
            t, _ = await loop.create_datagram_endpoint(lambda: self, ('0.0.0.0', 0)); port = t.get_extra_info('sockname')[1]
        self.io, self.local_port = t, port; rpi = int(rpi_ms * 1000); header = header and not heartbeat
        ot, to = 2 + (4 if header else 0) + output_size, 2 + input_size; large = max(ot, to) > 511; self.key = (random.getrandbits(16), VENDOR, random.getrandbits(32))
        par = lambda size, kind, prio: size | (kind << 13 | prio << 10) << (16 if large else 0)
        w = 'I' if large else 'H'; p = path(4, config) + logical(0x2c, output) + logical(0x2c, inp); self.to_id = random.getrandbits(32) | 1
        d = struct.pack(f'<BBIIHHIB3xI{w}I{w}BB', 10, 14, 0, self.to_id, *self.key, 2, rpi, par(ot, 2, 2), rpi, par(to, 1 if multicast_in else 2, 2), 1, len(p) // 2) + p
        self.cpath = p; self.header, self.run, self.output, self.input, self.received, self.sent, self.lost, self.last, self.count_in = header, True, bytearray(output_size), b'', 0, 0, 0, None, None
        try: a = await self.message(0x5b if large else 0x54, path(6, 1), d, [(0x8001, sockaddr('0.0.0.0', port))] if port != IO_PORT else ())
        except BaseException: t.close(); self.io = None; raise
        self.ot_id, self.to_id, *_, ot_api, to_api = struct.unpack_from('<IIHHIII', a); self.dest = (self.ip, IO_PORT); self.api = ot_api / 1e6; self.timeout = to_api / 1e6 * 16; self.group = None
        for kind, s in self.extra:
            ip, prt = parse_sockaddr(s)
            if kind == 0x8000 and prt: self.dest = (self.ip, prt)
            if kind == 0x8001 and ipaddress.IPv4Address(ip).is_multicast:
                self.group = socket.inet_aton(ip) + socket.inet_aton(self.wr.get_extra_info('sockname')[0])
                t.get_extra_info('socket').setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, self.group)
        self.started = time.monotonic(); self.open = asyncio.create_task(self.send())

    async def send(self):
        n = seq = 0; due = time.monotonic(); old = None
        while True:
            n = n + 1 & 0xffffffff; now = (self.run, bytes(self.output))
            if now != old: seq = seq + 1 & 0xffff; old = now
            m = struct.pack('<H', seq) + (struct.pack('<I', int(self.run)) if self.header else b'') + bytes(self.output)
            self.io.sendto(items((0x8002, struct.pack('<II', self.ot_id, n)), (0xb1, m)), self.dest); self.sent += 1
            due = max(due + self.api, time.monotonic() - 0.05); await asyncio.sleep(max(0, due - time.monotonic()))

    def datagram_received(self, d, addr):
        try: (t, a), (_, m) = parse_items(d)[:2]; cid, count = struct.unpack('<II', a)
        except (ValueError, struct.error): return
        if t != 0x8002 or cid != self.to_id or addr[0] != self.ip: return
        if self.count_in is not None:
            gap = count - self.count_in & 0xffffffff
            if not gap or gap >= 1 << 31: return
            self.lost += gap - 1
        self.count_in, self.last, self.input = count, time.monotonic(), m[2:]; self.received += 1
    def timed_out(self): return bool(self.open) and time.monotonic() - (self.last or self.started) > max(self.timeout, 1 if self.last else 3)

    async def close_io(self):
        if not self.open: return
        self.open.cancel(); self.open = None
        try: await self.message(0x4e, path(6, 1), struct.pack('<BBHHI', 10, 14, *self.key) + bytes([len(self.cpath) // 2, 0]) + self.cpath)
        except (CipError, ValueError, OSError, asyncio.TimeoutError, asyncio.IncompleteReadError): pass
        finally: self.io.close(); self.io = None
    async def close(self):
        await self.close_io()
        try: self.wr.write(encap(0x66, b'', self.session)); self.wr.close()
        except (OSError, AttributeError): pass
