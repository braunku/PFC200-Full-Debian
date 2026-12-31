"""pfc200-data: talks to the devices all the time, holds the global variables, copies values as the mappings say, and
offers the global variables and devices by MQTT. docs/DATALAYER.md describes it.

The web page and other local programs use the socket /run/pfc200-data.sock: one JSON object per line.
  {"op": "live"}                                    everything that changes: values, states, errors
  {"op": "write", "values": {"data/tank/level": 5}} set global variables or writable variables of devices
  {"op": "reload"}                                  the settings file has changed"""
import asyncio, contextlib, json, os, signal, struct, termios, time
import eip
from . import dataconf as dc, modbus, mqtt, nodeio

SOCKET = os.environ.get('PFC200_DATA_SOCKET', '/run/pfc200-data.sock')
LEASE = 5           # seconds until the I/O service switches our outputs off when we are gone


class Device:
    """One device: a task that keeps the connection. values has what was read, want what is to be written."""
    def __init__(self, layer, c):
        self.layer, self.c, self.vars = layer, c, {v['name']: v for v in c['variables']}
        self.values, self.bad, self.want, self.written = {}, {}, {}, {}
        self.ok, self.text, self.since = False, 'connecting', time.time(); self.good = self.failed = 0; self.ms = None
        self.wake = asyncio.Event(); self.printed = None
        self.task = asyncio.create_task(self.forever())
    def state(self, ok, text):
        if ok != self.ok or self.printed is None or not ok and text != self.text:
            if ok != self.ok: self.since = time.time()
            if text != self.printed: print(f'{self.c["name"]}: {text}', flush=True); self.printed = text
        self.ok, self.text = ok, text
        if not ok: self.values = {}; self.written = {}      # everything is written again when the device is back
    async def forever(self):
        pause = 1
        while True:
            try: await self.work(); pause = 1
            except eip.CipError as e: self.fail(f'the device refused: {e}')
            except (asyncio.TimeoutError, asyncio.IncompleteReadError): self.fail('no answer')
            except (ValueError, struct.error) as e: self.fail(str(e))
            except OSError as e: self.fail((e.strerror or str(e)).lower())
            except termios.error as e: self.fail(f'serial port: {e.args[-1]}')
            except asyncio.CancelledError: raise
            except Exception as e: self.fail(f'{type(e).__name__}: {e}')
            await asyncio.sleep(pause); pause = min(pause * 2, 10)
    def fail(self, text): self.failed += 1; self.state(False, text)
    def set(self, n, x):
        """Raises ValueError when the value does not fit"""
        v = self.vars[n]
        if self.want.get(n) == x and n in self.want: return
        dc.unscaled(v, x) if v['type'] != 'bool' else dc.convert(x, 'bool'); self.want[n] = x; self.wake.set()
    def get(self, n):
        """(value, None) or (None, reason)"""
        if n not in self.vars: return None, 'this variable does not exist'
        if not self.c['on']: return None, 'the device is switched off'
        if not self.ok: return None, self.text
        if n in self.bad: return None, self.bad[n]
        if self.vars[n]['access'] == 'w': return (self.want[n], None) if n in self.want else (None, 'not written yet')
        return (self.values[n], None) if n in self.values else (None, 'not read yet')
    async def close(self):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception): await self.task


class Off(Device):
    def __init__(self, layer, c): super().__init__(layer, c); self.ok, self.text = False, 'switched off'
    async def forever(self): pass


class Modbus(Device):
    def __init__(self, layer, c): self.reads = dc.blocks(c['variables']); super().__init__(layer, c)
    async def ask(self, **q):
        c = self.c; q = {'unit': c['unit'], 'timeout': c['timeout'], **q}; t = time.monotonic()
        if c['kind'] == 'modbus_tcp': _, _, a, _ = await self.layer.tcp.request({**q, 'host': c['host'], 'port': c['port']}, modbus.build(q))
        else:
            async with self.layer.rtu: _, _, a, _ = await asyncio.to_thread(modbus.rtu, {**q, **self.layer.c['serial']}, modbus.build(q), 2)
        self.ms = round((time.monotonic() - t) * 1000, 1); return modbus.parse(q, a) if a else {}
    async def write(self, n, x):
        v = self.vars[n]; a = v['address']
        if v['area'] == 'coil': r = await self.ask(fc=5, addr=a, values=[int(dc.convert(x, 'bool'))])
        elif v['type'] == 'bool':       # one bit: the others in this register must stay
            r = await self.ask(fc=3, addr=a, count=1)
            if 'words' in r: w = r['words'][0]; m = 1 << v['bit']; r = await self.ask(fc=6, addr=a, values=[w | m if dc.convert(x, 'bool') else w & ~m])
        else: w = dc.to_words(v, x); r = await self.ask(fc=6 if len(w) == 1 else 16, addr=a, values=w)
        if 'exception' in r: self.bad[n] = f'writing refused: {r["exception_text"]}'; return
        self.written[n] = x
        if self.bad.get(n, '').startswith('writing'): self.bad.pop(n)
    async def push(self, everything=False):
        for n, x in list(self.want.items()):
            if everything or n not in self.written or self.written[n] != x: await self.write(n, x)
    async def work(self):
        due = time.monotonic()
        while True:
            self.wake.clear()
            for b in self.reads:
                r = await self.ask(fc=b['fc'], addr=b['addr'], count=b['count'])
                for v in b['variables']:
                    n, at = v['name'], v['address'] - b['addr']
                    if 'exception' in r: self.values.pop(n, None); self.bad[n] = f'the device answers: {r["exception_text"]}'; continue
                    try: self.values[n] = bool(r['bits'][at]) if 'bits' in r else dc.from_words(v, r['words'][at:at + dc.words(v['type'])])
                    except ValueError as e: self.values.pop(n, None); self.bad[n] = str(e); continue
                    if not self.bad.get(n, '').startswith('writing'): self.bad.pop(n, None)
            if not self.reads and not self.want: await self.ask(fc=3, addr=0, count=1)       # any answer, also an exception, shows that it is there
            await self.push(self.c['cyclic']); self.good += 1; self.state(True, 'running')
            due = max(due + self.c['scan_ms'] / 1000, time.monotonic())
            while (left := due - time.monotonic()) > 0:         # new values go out at once
                try: await asyncio.wait_for(self.wake.wait(), left)
                except asyncio.TimeoutError: break
                self.wake.clear(); await self.push()
            await asyncio.sleep(0.005)


class Eip(Device):
    good = property(lambda s: s.s.received if s.s else 0, lambda s, v: None)
    def __init__(self, layer, c): self.s = None; super().__init__(layer, c)
    def image(self):
        b = bytearray(self.c['output_size'])
        for n, x in self.want.items(): dc.into_bytes(self.vars[n], x, b)
        return b
    async def work(self):
        c = self.c; s = eip.Scanner(c['host'])
        try:
            try: await s.connect()
            except asyncio.TimeoutError: raise ValueError(f'{c["host"]} does not answer') from None
            await s.open_io(c['output'], c['output_size'], c['input'], c['input_size'], c['config'], c['rpi_ms'], c['header'], c['multicast'], c['heartbeat'])
            s.output[:] = self.image(); self.s = s; ping = time.monotonic() + 20
            while True:
                if s.timed_out(): raise ValueError('the device does not send data any more' if s.last else 'the device accepted the connection, but sends no data')
                if s.open.done(): raise ValueError('sending failed')
                if s.last:
                    if len(s.input) < c['input_size']: raise ValueError(f'the device sends {len(s.input)} bytes instead of {c["input_size"]}')
                    for n, v in self.vars.items():
                        try: self.values[n] = dc.from_bytes(v, s.input if v['area'] == 'in' else s.output)
                        except ValueError as e: self.values.pop(n, None); self.bad[n] = str(e)
                        else: self.bad.pop(n, None)
                    self.ms = round(s.api * 1000, 1); self.state(True, 'running')
                if time.monotonic() > ping: ping = time.monotonic() + 20; await s.exchange(0x63)      # keeps the TCP session from being closed as idle
                self.wake.clear()
                with contextlib.suppress(asyncio.TimeoutError): await asyncio.wait_for(self.wake.wait(), max(0.02, min(0.1, c['rpi_ms'] / 1000)))
                s.output[:] = self.image()
        finally:
            self.s = None
            with contextlib.suppress(Exception): await asyncio.wait_for(s.close(), 2)


class Broker:
    """The global variables and devices by MQTT, with the connection settings of the page MQTT"""
    def __init__(self, layer):
        self.layer, self.c = layer, mqtt.load(); self.sent, self.online, self.error, self.due = {}, False, None, 0; self.counts = {'published': 0, 'received': 0, 'refused': 0}
        self.prefix = '/'.join(x for x in (self.c['base'], mqtt.node_name(self.c)) if x); loop = asyncio.get_running_loop()
        self.client = x = mqtt.connection(self.c, f'pfc200-{mqtt.node_name(self.c)}-data'); x.will_set(f'{self.prefix}/data-status', '{"online":false}', 1, True)
        def connected(client, _, flags, reason, props):
            if reason.is_failure: self.error = str(reason); return
            self.sent.clear(); self.error, self.online = None, True; self.due = 0; client.publish(f'{self.prefix}/data-status', '{"online":true}', 1, True)
            if layer.c['mqtt_write']: client.subscribe([(f'{self.prefix}/data/#', 1), (f'{self.prefix}/devices/+/set', 1), (f'{self.prefix}/devices/+/+/set', 1)])
        def gone(client, _, flags, reason, props): self.online = False; self.error = self.error or f'connection lost: {reason}'
        def message(client, _, m):
            t = m.topic[len(self.prefix) + 1:]
            if t.endswith('/set') and not m.retain and len(m.payload) <= 65536: loop.call_soon_threadsafe(self.handle, t, m.payload)      # stored commands do not count
        x.on_connect, x.on_disconnect, x.on_message = connected, gone, message
        x.on_connect_fail = lambda *a: setattr(self, 'error', f"no connection to {self.c['host']} port {self.c['port']}")
        x.connect_async(self.c['host'], self.c['port'], 30); x.loop_start()
    def handle(self, topic, payload):
        self.counts['received'] += 1; a = {'topic': topic}
        try:
            text = payload.decode('utf-8', 'replace').strip()
            try: q = json.loads(text)
            except ValueError: q = text
            p = topic.split('/')[:-1]
            if p[0] == 'data':
                values = {'data/' + k: v for k, v in dc.flatten(q, tuple(p[1:])).items() if k}
                if len(p) == 1 and not isinstance(q, dict): raise ValueError('send an object, for example {"tank": {"level": 5}}')
            elif len(p) == 3: values = {f'dev/{p[1]}/{p[2]}': q}
            elif isinstance(q, dict): values = {f'dev/{p[1]}/{k}': v for k, v in q.items()}
            else: raise ValueError('send an object, for example {"speed": 5}')
            self.layer.write(values); a['ok'] = True; self.due = 0
        except ValueError as e: a.update(ok=False, error=str(e)); self.counts['refused'] += 1
        self.client.publish(f'{self.prefix}/data-reply', json.dumps(a, ensure_ascii=False), 1)
    def publish(self, topic, value):
        text = json.dumps(value, separators=(',', ':'), ensure_ascii=False)
        if self.sent.get(topic) != text and self.client.publish(f'{self.prefix}/{topic}', text, 0, True).rc == 0: self.sent[topic] = text; self.counts['published'] += 1
    def poll(self):
        if not self.online or time.monotonic() < self.due: return
        self.due = time.monotonic() + self.c['interval_ms'] / 1000; l = self.layer; now = {'data'}; self.publish('data', dc.build(l.object, l.data))
        for k, v in l.data.items(): t = f'data/{k}'; self.publish(t, v); now.add(t)
        for n, d in l.devices.items():
            t = f'devices/{n}'; now.add(t); self.publish(t, {'online': d.ok, 'state': d.text, 'values': {k: x for k in d.vars if (x := d.get(k)[0]) is not None}})
        for t in set(self.sent) - now: self.client.publish(f'{self.prefix}/{t}', '', 0, True); self.sent.pop(t)
    def close(self):
        if self.online:
            with contextlib.suppress(Exception): self.client.publish(f'{self.prefix}/data-status', '{"online":false}', 1, True).wait_for_publish(1)
        self.client.disconnect(); self.client.loop_stop()
    def status(self): return {'online': self.online, 'error': self.error, 'prefix': self.prefix, **self.counts}


class Layer:
    def __init__(self):
        self.c, self.devices, self.data, self.object = dc.load(), {}, {}, {}; self.tcp, self.rtu = modbus.Tcp(), asyncio.Lock(); self.node = nodeio.Node('data', '', True, True, 'the data layer')
        self.maps, self.order, self.driven, self.broker, self.broker_key = [], [], {}, None, None; self.io_error = None; self.points = {}; self.reloading = asyncio.Lock(); self.cycle_ms = 0; self.last_io = 0
    KIND = {'modbus_tcp': Modbus, 'modbus_rtu': Modbus, 'eip': Eip}

    async def reload(self):
        async with self.reloading:
            c = dc.check({}, dc.load()); serial = c['serial'] != self.c['serial']; self.c = c; self.object, start = dc.parse_globals(c['globals'])
            # a value stays when its variable is still there and has the same kind
            self.data = {k: self.data[k] if k in self.data and dc.kind(self.data[k]) == dc.kind(v) else v for k, v in start.items()}
            new = {d['name']: d for d in c['devices']}
            gone = [n for n, d in self.devices.items() if new.get(n) != d.c or serial and d.c['kind'] == 'modbus_rtu']; await asyncio.gather(*(self.devices.pop(n).close() for n in gone)); before = self.driven
            self.maps = [{**m, 'text': 'waiting', 'ok': None} for m in c['maps']]; self.order = dc.ordered(c['maps']); self.driven = {dc.same_place(dc.ends(self.maps[i])[1]): i for i in self.order}
            self.devices = {n: self.devices.get(n) or (self.KIND[d['kind']] if d['on'] else Off)(self, d) for n, d in new.items()}
            for r in set(before) - set(self.driven):        # no mapping writes this any more. EtherNet/IP outputs go off, Modbus registers stay as they are
                a, n, *k = r.split('/')
                if a == 'dev' and n in self.devices: self.devices[n].want.pop(k[0], None)
            key = c['mqtt'] and json.dumps([mqtt.load(), c['mqtt_write'], mqtt.node_name(mqtt.load())])
            if key != self.broker_key:
                if self.broker: await asyncio.to_thread(self.broker.close); self.broker = None
                self.broker_key = key
                if key:
                    try: self.broker = Broker(self)
                    except (OSError, ValueError) as e: self.broker_key = None; self.broker_error = str(e); print('mqtt:', e, flush=True)

    # --- values
    def get(self, r):
        a, _, b = r.partition('/')
        if a == 'data': return (self.data[b], None) if b in self.data else (None, 'this global variable does not exist')
        if a == 'dev': n, _, v = b.partition('/'); return self.devices[n].get(v) if n in self.devices else (None, 'this device does not exist')
        if self.io_error: return None, self.io_error
        return (self.points[r]['value'], None) if r in self.points else (None, 'there is no such channel')
    def kind_of(self, r):
        """Kind of a destination, or ValueError with the reason why it cannot be written"""
        a, _, b = r.partition('/')
        if a == 'data':
            if b not in self.data: raise ValueError('this global variable does not exist')
            return dc.kind(self.data[b])
        if a == 'dev':
            n, _, v = b.partition('/'); d = self.devices.get(n); v = d and d.vars.get(v)
            if not d: raise ValueError('this device does not exist')
            if not v: raise ValueError(f'{n} has no variable {b.partition("/")[2]}')
            if v['access'] == 'r': raise ValueError('this variable can only be read')
            return 'bool' if v['type'] == 'bool' else 'number'
        if '/in/' in r or '/raw_in/' in r: raise ValueError('an input cannot be written')
        if self.io_error: raise ValueError(self.io_error)
        if r not in self.points: raise ValueError('there is no such output')
        return 'bool' if self.points[r]['bit'] else 'number'

    def write(self, values):
        """From the web page or MQTT. Checks everything before it changes anything"""
        if not isinstance(values, dict) or not values: raise ValueError('nothing to write')
        todo = []
        for r, x in values.items():
            name = r.partition('/')[2]
            if not isinstance(x, (bool, int, float, str)) or isinstance(x, float) and x - x: raise ValueError(f'{name}: send a number, a text, true or false')
            if r.startswith('io/'): raise ValueError('outputs of modules are set by a mapping, or on the page I/O modules')
            try: x = dc.convert(x, self.kind_of(r))
            except ValueError as e: raise ValueError(f'{name}: {e}') from None
            if r in self.driven: raise ValueError(f'{name} is set by mapping {self.driven[r] + 1}')
            if r.startswith('dev/'):
                _, n, v = r.split('/', 2)
                try: dc.unscaled(self.devices[n].vars[v], x)
                except ValueError as e: raise ValueError(f'{name}: {e}') from None
                if not self.devices[n].ok: raise ValueError(f'{n}: {self.devices[n].text}')
            todo.append((r, x))
        for r, x in todo:
            if r.startswith('data/'): self.data[r[5:]] = x
            else: _, n, v = r.split('/', 2); self.devices[n].set(v, x)

    # --- modules
    def poll_io(self):
        s = self.node.poll(lease=LEASE); self.io_error = None if s.get('running') else s.get('error') or 'the module bus is not running'; p = {}
        if not self.io_error:
            for m in self.node.mods:
                d = nodeio.digital(m)
                for side, xs in (('in', m['ins']), ('out', m['outs'])):
                    for i, x in enumerate(xs):
                        p[f"io/{m['pos']}/{side}/{i + 1}"] = {'value': self.node.value(m, x), 'bit': d, 'raw': x['v'], 'module': m, 'channel': i + 1}
                        if not d: p[f"io/{m['pos']}/raw_{side}/{i + 1}"] = {'value': x['v'], 'bit': False, 'raw': x['v'], 'module': m, 'channel': i + 1}
        self.points = p
    def io_items(self, r, x):
        p = self.points[r]; return self.node.items(p['module']['pos'], {'raw_outputs' if '/raw_out/' in r else 'outputs': {str(p['channel']): x}})[0]

    async def cycle(self):
        uses = any(m['on'] and (m['left'].startswith('io/') or m['right'].startswith('io/')) for m in self.maps)
        if uses or time.monotonic() - self.last_io > 1: await asyncio.to_thread(self.poll_io); self.last_io = time.monotonic()
        out = []; no = self.node.why_not() if uses else None
        for i in self.order:
            m = self.maps[i]; src, dst = dc.ends(m)
            try:
                kind = self.kind_of(dst); x, bad = self.get(src)
                if bad and m['fault'] == 'hold': m['ok'], m['text'] = False, f'{bad}; the last value stays'; continue
                x = {'bool': False, 'number': 0, 'text': ''}[kind] if bad else dc.convert(x, kind)
                if m['invert'] and not bad and kind == 'bool': x = not x
                if dst.startswith('data/'): self.data[dst[5:]] = x
                elif dst.startswith('dev/'):
                    _, n, v = dst.split('/', 2); d = self.devices[n]; d.set(v, x)
                    if not bad and not d.ok: bad = d.text
                    elif not bad and v in d.bad: bad = d.bad[v]
                else:
                    item = self.io_items(dst, x)
                    if not bad and no: bad = no
                    if not no and item['value'] != self.points[dst]['raw']: out.append((m, item))
                m['ok'], m['text'] = not bad, bad or 'working'
            except ValueError as e: m['ok'], m['text'] = False, str(e)
        if out:
            try: await asyncio.to_thread(self.node.write, [i for _, i in out])
            except (ValueError, OSError) as e:
                for m, _ in out: m['ok'], m['text'] = False, str(e)

    # --- socket
    def live(self):
        v, bad = {f'data/{k}': x for k, x in self.data.items()}, {}
        for r, p in self.points.items(): v[r] = p['value']
        for n, d in self.devices.items():
            for k in d.vars:
                x, b = d.get(k)
                if b: bad[f'dev/{n}/{k}'] = b
                else: v[f'dev/{n}/{k}'] = x
        return {'rev': self.c['rev'], 'values': v, 'bad': bad, 'driven': self.driven, 'io_error': self.io_error, 'cycle_ms': round(self.cycle_ms, 1), 'maps': [{'ok': m['ok'], 'text': m['text']} if m['on'] else {'ok': None, 'text': 'switched off'} for m in self.maps],
                'devices': {n: {'on': d.c['on'], 'ok': d.ok and not d.bad, 'connected': d.ok, 'text': f'{len(d.bad)} of {len(d.vars)} variables fail' if d.ok and d.bad else d.text, 'since': int(d.since), 'scans': d.good, 'failed': d.failed, 'ms': d.ms} for n, d in self.devices.items()},
                'mqtt': self.broker.status() if self.broker else {'online': False, 'error': getattr(self, 'broker_error', None)} if self.c['mqtt'] else None}
    async def client(self, rd, wr):
        try:
            while line := await rd.readline():
                try:
                    q = json.loads(line); op = q['op']; r = {}
                    if op == 'live': r = self.live()
                    elif op == 'write': self.write(q['values'])
                    elif op == 'reload': await self.reload()
                    else: raise ValueError('unknown operation')
                except (ValueError, KeyError, TypeError) as e: r = {'error': str(e) or type(e).__name__}
                wr.write(json.dumps(r).encode() + b'\n'); await wr.drain()
        except (OSError, ValueError): pass
        finally: wr.close()

    async def main(self):
        done = asyncio.Event(); loop = asyncio.get_running_loop()
        for s in (signal.SIGTERM, signal.SIGINT): loop.add_signal_handler(s, done.set)
        await self.reload(); old = os.umask(0o177)
        with contextlib.suppress(FileNotFoundError): os.unlink(SOCKET)
        server = await asyncio.start_unix_server(self.client, SOCKET, limit=1 << 21); os.umask(old); print(f'running: {len(self.devices)} devices, {len(self.data)} global variables, {len(self.maps)} mappings', flush=True)
        async def cycles():
            while not done.is_set():
                t = time.monotonic()
                try:
                    async with self.reloading: await self.cycle()
                    if self.broker: self.broker.poll()
                except Exception as e: print(f'cycle: {type(e).__name__}: {e}', flush=True)
                used = time.monotonic() - t; self.cycle_ms = self.cycle_ms * 0.9 + used * 100
                with contextlib.suppress(asyncio.TimeoutError): await asyncio.wait_for(done.wait(), max(0.02, self.c['cycle_ms'] / 1000 - used))
        t = asyncio.create_task(cycles()); await done.wait()
        await asyncio.wait([t], timeout=5)          # not cancelled: a request still running in its thread would renew the lease after we gave it up
        with contextlib.suppress(OSError): self.node.iod(op='status', source='data', lease=0)             # outputs that we set go off
        await asyncio.gather(*(d.close() for d in self.devices.values()))
        if self.broker: await asyncio.to_thread(self.broker.close)
        server.close()
        with contextlib.suppress(FileNotFoundError): os.unlink(SOCKET)          # newer Python versions have removed it already


if __name__ == '__main__': asyncio.run(Layer().main())
