"""Files in the home directory of the normal user, for the page Storage. Runs as a separate program with the rights of this user,
so links and mistakes cannot reach more than the user can. Only the standard library; the web server starts it without "site".

  files.py list HOME DIR             -> one JSON object
  files.py get HOME FILE             -> one line of JSON with the size, then the content
  files.py put HOME FILE SIZE new|replace   reads the content from stdin -> one JSON object
An error is {"error": text}."""
import json, os, signal, stat, sys, tempfile

SPARE = 50 << 20            # stays free on the card
MOST = 2000                 # entries in one list
CHUNK = 1 << 18


class Error(Exception): pass

def inside(home, path, parent=False):
    """Real path of something in the home directory. With parent the last part does not have to exist"""
    if '\0' in path or path.startswith('/') or '..' in path.split('/'): raise Error('this path is not in the home directory')
    home = os.path.realpath(home); head, name = os.path.split(path) if parent else (path, '')
    real = os.path.realpath(os.path.join(home, head), strict=True)
    if os.path.commonpath((home, real)) != home: raise Error('this leads out of the home directory')
    if parent and (name in ('', '.', '..') or len(name.encode(errors='surrogateescape')) > 240): raise Error('this file name is not possible')
    return os.path.join(real, name) if parent else real

def listing(home, path):
    real = inside(home, path); l = []; more = False
    with os.scandir(real) as entries:
        for e in entries:
            if len(l) == MOST: more = True; break
            try: s = e.stat()
            except OSError: s = e.stat(follow_symlinks=False)         # a link to nowhere
            kind = 'dir' if stat.S_ISDIR(s.st_mode) else 'file' if stat.S_ISREG(s.st_mode) else 'other'
            try: e.name.encode(); name = e.name
            except UnicodeEncodeError: name, kind = e.name.encode(errors='surrogateescape').decode(errors='replace'), 'other'
            l.append({'name': name, 'kind': kind, 'size': s.st_size, 'time': int(s.st_mtime), 'link': e.is_symlink()})
    v = os.statvfs(real); return {'entries': l, 'more': more, 'free': max(0, v.f_bavail * v.f_frsize - SPARE), 'writable': os.access(real, os.W_OK | os.X_OK)}

def get(home, path, out):
    fd = os.open(inside(home, path), os.O_RDONLY | os.O_NONBLOCK); s = os.fstat(fd)
    if not stat.S_ISREG(s.st_mode): raise Error('only normal files can be downloaded')
    with open(fd, 'rb', buffering=0) as f:
        out.write(json.dumps({'size': s.st_size}).encode() + b'\n'); left = s.st_size
        while left and (b := f.read(min(left, CHUNK))): out.write(b); left -= len(b)
        out.flush()

def put(home, path, size, replace, source):
    real = inside(home, path, True); folder, name = os.path.split(real); v = os.statvfs(folder)
    if os.path.isdir(real): raise Error(f'there is a folder called {name}')
    if not replace and os.path.lexists(real): raise Error(f'{name} is already there')
    if size > v.f_bavail * v.f_frsize - SPARE: raise Error('not enough space')
    fd, temp = tempfile.mkstemp(prefix='.upload-', dir=folder)
    try:
        with open(fd, 'wb') as f:
            left = size
            while left and (b := source.read(min(left, CHUNK))): f.write(b); left -= len(b)
            if left: raise Error('the upload was interrupted')
            try: mode = stat.S_IMODE(os.lstat(real).st_mode) & 0o777 if os.path.isfile(real) and not os.path.islink(real) else 0o644
            except OSError: mode = 0o644
            f.flush(); os.fchmod(f.fileno(), mode); os.fsync(f.fileno())
        if replace: os.replace(temp, real); temp = None
        else: os.link(temp, real)              # fails if somebody has made the file meanwhile
    except FileExistsError: raise Error(f'{name} is already there') from None
    finally:
        if temp: os.unlink(temp)
    return {'size': size}

def main(op, home, path, *more):
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(1)); out = sys.stdout.buffer; os.umask(0o022)
    try:
        if op == 'get': get(home, path, out); return
        r = listing(home, path) if op == 'list' else put(home, path, int(more[0]), more[1] == 'replace', sys.stdin.buffer)
    except Error as e: r = {'error': str(e)}
    except BrokenPipeError: os._exit(1)        # the browser has gone
    except OSError as e: r = {'error': e.strerror or str(e)}
    out.write(json.dumps(r).encode() + b'\n'); out.flush()

if __name__ == '__main__': main(*sys.argv[1:])
