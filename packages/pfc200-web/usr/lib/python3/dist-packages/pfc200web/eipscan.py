"""EtherNet/IP scanner for the web page: the browser talks to us by websocket, we talk to the adapter."""
import asyncio, contextlib, json, struct
from aiohttp import web, WSMsgType
import eip

def whole(q, k, lo, hi):
    v = q[k]
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi: raise ValueError(f'{k} must be a whole number from {lo} to {hi}')
    return v

async def serve(r, allowed):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 16); await ws.prepare(r); r['ws'] = ws; s = None
    async def end():
        nonlocal s
        old, s = s, None
        if old: await old.close()
    async def connect(q):
        """Session with the device; keeps the one we have if it is the same device"""
        nonlocal s
        host = str(q['host']).strip()
        if not host: raise ValueError('enter the host name or address of the device')
        if s and s.host == host: return
        await end(); n = eip.Scanner(host)
        try: await n.connect()
        except asyncio.TimeoutError: raise ValueError(f'{host} does not answer') from None
        except OSError as e: raise ValueError(f'no connection to {host} port {eip.PORT}: {(e.strerror or str(e)).lower()}') from None
        s = n
    async def live():
        while True:
            await asyncio.sleep(0.2)
            if not s or not s.open: continue
            if s.timed_out():
                await end(); await ws.send_json({'t': 'closed', 'text': 'The device does not send data any more. The connection was closed.', 'bad': True}); continue
            if s.open.done(): await end(); await ws.send_json({'t': 'closed', 'text': 'Sending failed. The connection was closed.', 'bad': True}); continue
            await ws.send_json({'t': 'io', 'input': bytes(s.input).hex(), 'output': bytes(s.output).hex(), 'run': s.run, 'received': s.received, 'sent': s.sent, 'lost': s.lost})
    async def work(q):
        op = q['op']
        if op == 'discover':
            target = str(q.get('target') or '').strip()
            try: l = await eip.discover(target or '255.255.255.255')
            except OSError as e: raise ValueError(f'the search did not work: {(e.strerror or str(e)).lower()}') from None
            return {'t': 'devices', 'devices': l}
        if op == 'auto':
            await connect(q); a = await s.auto(q.get('want', 'all'), bool(q.get('status', True)), bool(q.get('inputs_only'))); return {'t': 'auto', 'host': s.host, **a}
        if op == 'size':
            await connect(q); return {'t': 'size', 'instance': q['instance'], 'size': await s.size(whole(q, 'instance', 1, 65535))}
        if op == 'open':
            await connect(q)
            await s.open_io(whole(q, 'output', 1, 65535), whole(q, 'output_size', 0, 4000), whole(q, 'input', 1, 65535), whole(q, 'input_size', 0, 4000), whole(q, 'config', 1, 65535), whole(q, 'rpi_ms', 5, 10000),
                            bool(q.get('header', True)), bool(q.get('multicast')), bool(q.get('heartbeat')))
            s.run = bool(q.get('run', True)); return {'t': 'open', 'rpi_ms': s.api * 1000, 'group': bool(s.group), 'port': s.local_port}
        if not s or not s.open: raise ValueError('connect first')
        if op == 'run': s.run = bool(q['on']); return None
        if op == 'set':
            i = whole(q, 'byte', 0, len(s.output) - 1)
            if 'bit' in q: b = 1 << whole(q, 'bit', 0, 7); s.output[i] = s.output[i] | b if q['value'] else s.output[i] & ~b
            else: s.output[i] = whole(q, 'value', 0, 255)
            return None
        if op == 'close': await s.close_io(); return {'t': 'closed', 'text': 'Disconnected'}
        raise ValueError('unknown operation')
    task = asyncio.create_task(live())
    try:
        async for m in ws:
            if m.type != WSMsgType.TEXT or not allowed(): break
            try: a = await work(json.loads(m.data))
            except eip.CipError as e: a = {'t': 'error', 'text': f'The device refused: {e}'}
            except (ValueError, KeyError, TypeError, struct.error) as e: a = {'t': 'error', 'text': str(e) or 'invalid request'}
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError):
                with contextlib.suppress(Exception): await end()
                a = {'t': 'error', 'text': 'the connection to the device was lost'}
            if a: await ws.send_json(a)
    except ConnectionError: pass
    finally:
        task.cancel()
        with contextlib.suppress(Exception): await end()
    return ws
