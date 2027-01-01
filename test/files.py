#!/usr/bin/env python3
"""Tests upload and download of files on the page Storage. Makes a user, so run it as root in a Debian container with python3-aiohttp and python3-paho-mqtt:
  docker run --rm -v $PWD:/r:ro IMAGE python3 /r/test/files.py"""
import hashlib, http.client, json, os, pwd, socket, subprocess, sys, tempfile, time, urllib.parse
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); D = tempfile.mkdtemp(); bad = 0
def check(name, got, want=True):
    global bad; ok = got == want; bad += not ok; print('ok  ' if ok else 'FAIL', name, '' if ok else f'got {got!r}, want {want!r}', flush=True)
LIB = ':'.join(f'{R}/packages/{p}/usr/lib/python3/dist-packages' for p in ('pfc200-kbus', 'pfc200-web')); PORT = 18099
subprocess.run(['useradd', '-m', '-u', '1000', 'tester'], check=True); H = pwd.getpwnam('tester').pw_dir
env = {**os.environ, 'PYTHONPATH': LIB, 'PYTHONDONTWRITEBYTECODE': '1', 'PFC200_ETC': D, 'PFC200_WEB_PORT': str(PORT)}
subprocess.run([sys.executable, '-c', 'from pfc200web import __main__ as m; m.setup_done = lambda: 0; m.set_password("test-password-1")'], env=env, check=True)
srv = subprocess.Popen([sys.executable, '-m', 'pfc200web'], env=env); cookie = ''
def call(method, url, body=None, /, origin=True, login=True, **q):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60); u = url + ('?' + urllib.parse.urlencode(q) if q else '')
    c.request(method, u, body, {**({'Origin': f'http://127.0.0.1:{PORT}'} if origin else {}), **({'Cookie': cookie} if login else {})}); r = c.getresponse(); b = r.read(); c.close(); return r.status, b, r.headers
def error(r): return json.loads(r[1]).get('error', '') if r[0] != 200 else 'accepted'
def names(path='', **q): return sorted(x['name'] for x in json.loads(call('GET', '/api/files', path=path)[1])['entries'])
def user(cmd): subprocess.run(['runuser', '-u', 'tester', '--', 'sh', '-c', cmd], cwd=H, check=True)
try:
    for _ in range(100):
        try: call('GET', '/api/session'); break
        except OSError: time.sleep(0.2)
    cookie = call('POST', '/api/login', json.dumps({'password': 'test-password-1'}))[2]['Set-Cookie'].split(';')[0]
    print('--- access')
    check('list needs a login', call('GET', '/api/files', login=False)[0], 401); check('download needs a login', call('GET', '/api/files/get', login=False, path='.profile')[0], 401); check('upload needs a login', call('PUT', '/api/files', b'x', login=False, path='no')[0], 401)
    check('upload from another site is refused', call('PUT', '/api/files', b'x', origin=False, path='no')[0], 403); check('nothing was written', os.path.exists(f'{H}/no'), False)
    print('--- files')
    data = os.urandom(3 << 20) + b'end'; check('upload', call('PUT', '/api/files', data, path='a file.bin')[0], 200); s = os.stat(f'{H}/a file.bin'); check('belongs to the user, mode 644', (s.st_uid, s.st_gid, s.st_mode & 0o777), (1000, 1000, 0o644))
    r = call('GET', '/api/files/get', path='a file.bin'); check('download is the same', r[1] == data); check('is a download', r[2]['Content-Disposition'].startswith('attachment; filename="a file.bin"')); check('no guessing of types', (r[2]['Content-Type'], r[2]['X-Content-Type-Options']), ('application/octet-stream', 'nosniff'))
    for n in ('größe "1" ✓.txt', "<img src=x onerror=alert(1)>", '-rf', '%2e%2e', 'back\\slash', "it's;$(id)\n.txt"):
        check(f'name {n!r}', call('PUT', '/api/files', n.encode(), path=n)[0], 200); r = call('GET', '/api/files/get', path=n); check('  comes back', (r[1].decode(), n in names()), (n, True)); check('  header is one line', '\n' in r[2]['Content-Disposition'], False)
    check('empty file', (call('PUT', '/api/files', b'', path='empty')[0], call('GET', '/api/files/get', path='empty')[1]), (200, b''))
    user('mkdir -p sub/deep; echo old > sub/script; chmod 750 sub/script'); check('folder', names('sub'), ['deep', 'script']); check('upload into a folder', call('PUT', '/api/files', b'1', path='sub/deep/x')[0], 200)
    check('existing file is kept', 'already there' in error(call('PUT', '/api/files', b'new', path='sub/script'))); check('  unchanged', open(f'{H}/sub/script').read(), 'old\n')
    check('replace', call('PUT', '/api/files', b'new', path='sub/script', replace=1)[0], 200); check('  new content, same mode', (open(f'{H}/sub/script').read(), os.stat(f'{H}/sub/script').st_mode & 0o777), ('new', 0o750))
    check('a folder is never replaced', 'folder' in error(call('PUT', '/api/files', b'1', path='sub/deep', replace=1)))
    print('--- outside')
    open('/root/secret', 'w').write('secret'); open('/tmp/open', 'w').write('open'); os.chmod('/tmp/open', 0o644); user('ln -s /etc out; ln -s /root/secret s; ln -s /tmp/open o; ln -s sub inner; ln -s /nowhere broken; mkfifo pipe')
    for p in ('../../etc/passwd', '/etc/passwd', 'out/passwd', 's', 'o', 'sub/../../x', '..'): check(f'download {p}', call('GET', '/api/files/get', path=p)[0], 400) if p != 's' else check('download of a link to a file of root', call('GET', '/api/files/get', path=p)[0] in (400, 502))
    for p in ('../x', '/tmp/x', 'out/x', '', '.', '..', 'sub/', 'x' * 250, 'nowhere/x'): check(f'upload {p[:20]!r}', call('PUT', '/api/files', b'1', path=p)[0], 400)
    check('list outside', [call('GET', '/api/files', path=p)[0] for p in ('out', '..', '/')], [400] * 3); check('a link inside works', names('inner'), ['deep', 'script']); check('a pipe does not block', 'normal files' in error(call('GET', '/api/files/get', path='pipe')))
    check('replacing a link replaces the link only', (call('PUT', '/api/files', b'mine', path='o', replace=1)[0], open('/tmp/open').read(), os.path.islink(f'{H}/o')), (200, 'open', False)); check('a link to nowhere is not overwritten', 'already there' in error(call('PUT', '/api/files', b'1', path='broken')))
    os.mkdir(f'{H}/rootdir', 0o755); check('no more rights than the user', 'ermission' in error(call('PUT', '/api/files', b'1', path='rootdir/x'))); check('  the list says so', json.loads(call('GET', '/api/files', path='rootdir')[1])['writable'], False)
    open(f'{H}'.encode() + b'/\xff\xfe', 'w').close(); check('a name that is not text does not break the list', len([n for n in names() if '\ufffd' in n]), 1)
    print('--- large and interrupted')
    free = json.loads(call('GET', '/api/files')[1])['free']; c = socket.create_connection(('127.0.0.1', PORT)); head = lambda p, n: f'PUT /api/files?path={p} HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nOrigin: http://127.0.0.1:{PORT}\r\nCookie: {cookie}\r\nContent-Length: {n}\r\n\r\n'.encode()
    c.sendall(head('toolarge', free + (1 << 30)) + b'x' * 1000); c.settimeout(10); check('more than fits is refused', b'not enough space' in c.recv(4000)); c.close()
    c = socket.create_connection(('127.0.0.1', PORT)); c.sendall(head('half', 1 << 24) + b'x' * (1 << 20)); time.sleep(1); check('goes to a hidden file first', len([n for n in names() if n.startswith('.upload-')]), 1); c.close(); time.sleep(1.5)
    check('interrupted upload leaves nothing', [n for n in names() if n == 'half' or n.startswith('.upload-')], [])
    rss = lambda: int(next(l for l in open(f'/proc/{srv.pid}/status') if 'VmHWM' in l).split()[1]) // 1024
    big = 300 << 20; before = rss(); f = open('/tmp/big', 'wb'); [f.write(os.urandom(1 << 20)) for _ in range(300)]; f.close(); c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120)
    with open('/tmp/big', 'rb') as f: c.request('PUT', '/api/files?path=big', f, {'Origin': f'http://127.0.0.1:{PORT}', 'Cookie': cookie, 'Content-Length': str(big)}); check('300 MB up', c.getresponse().status, 200)
    c.close(); c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120); c.request('GET', '/api/files/get?path=big', headers={'Cookie': cookie}); r = c.getresponse(); x = hashlib.sha256()
    while b := r.read(1 << 20): x.update(b)
    check('300 MB down, same checksum', x.hexdigest(), hashlib.sha256(open('/tmp/big', 'rb').read()).hexdigest()); print('     memory of the server before and after:', before, rss(), 'MB'); check('memory stays small', rss() - before < 40)
    c = socket.create_connection(('127.0.0.1', PORT)); c.sendall(f'GET /api/files/get?path=big HTTP/1.1\r\nHost: x\r\nCookie: {cookie}\r\n\r\n'.encode()); c.recv(1000); c.close(); time.sleep(2)
    check('no program is left over', subprocess.run(['sh', '-c', "cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' ' ' | grep -c 'pfc200web/[f]iles.py'"], capture_output=True, text=True).stdout.strip(), '0'); check('server is alive', call('GET', '/api/files')[0], 200)
finally: srv.terminate(); srv.wait(10)
print(f'\n{bad} failures'); sys.exit(bool(bad))
