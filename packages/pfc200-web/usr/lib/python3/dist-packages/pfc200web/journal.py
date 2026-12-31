"""Deletes entries from the journal. journald can only drop whole files, so files that hold matching entries are written again
without them: journalctl exports the file, the matching entries are left out, systemd-journal-remote writes a new file.
The entries then get their old numbers back. With new ones journalctl hides entries where the clock has jumped."""
import glob, json, os, re, shutil, struct, subprocess, sys, time
from . import system

IMPORT = '/usr/lib/systemd/systemd-journal-remote'
CURSOR = re.compile(rb'"__CURSOR"\s*:\s*"([^"]+)"')

def entries(f):
    """(cursor, raw bytes) of every entry of "journalctl -o export" """
    raw, cursor = [], b''
    while line := f.readline():
        if line == b'\n':
            if raw: yield cursor, b''.join(raw) + b'\n'
            raw, cursor = [], b''; continue
        raw.append(line)
        if line.startswith(b'__CURSOR='): cursor = line[9:-1]
        elif b'=' not in line:                                  # binary: name, length, data
            n = f.read(8); raw += [n, f.read(int.from_bytes(n, 'little') + 1)]
    if raw: yield cursor, b''.join(raw) + b'\n'

def matching(where, args):
    p = subprocess.Popen(['journalctl', *where, '-q', '--no-pager', '-o', 'json', '--output-fields=PRIORITY', *args], stdout=subprocess.PIPE)
    with p.stdout as f:
        for l in f:
            if m := CURSOR.search(l): yield m[1]
    p.wait()

def fixed(q):
    """The filter of the page with a fixed start time"""
    a = system.log_filter(q); return [f"--since=@{int(time.time()) - {'1h': 3600, '24h': 86400, '7d': 604800}[q['since']]}" if x.startswith('--since') else x for x in a]
def count(q): return sum(1 for _ in matching(system.JOURNAL, fixed(q)))

def clear(q):
    args = fixed(q); deleted = 0; own = system.JOURNAL[1:]          # own directory: tests
    if not own: system.run('journalctl', '--sync', check=False); system.run('journalctl', '--rotate', timeout=60)
    files = [f for d in own or ('/var/log/journal', '/run/log/journal') for g in ('*@*.journal', '*.journal~') for f in glob.glob(f'{d}/{g}' if own else f'{d}/*/{g}')]
    for f in files:
        hits = {hash(c) for c in matching([f'--file={f}'], args)}
        if hits: deleted += rewrite(f, hits) if args else len(hits)
        if not args: os.unlink(f)
    return deleted

def renumber(f, cursors):
    """Give the entries of a new file the sequence ID and numbers in these cursors. Layout: systemd.io/JOURNAL_FILE_FORMAT"""
    part = [dict(x.split('=', 1) for x in c.decode().split(';')) for c in cursors]; ids = {x['s'] for x in part}
    if len(ids) != 1: raise ValueError('the log file has more than one sequence')
    with open(f, 'r+b') as j:
        h = j.read(272); u = lambda o: struct.unpack_from('<Q', h, o)[0]; at, tail, n = u(88), u(136), 0
        if h[:8] != b'LPKSHHRH' or u(152) != len(part): raise ValueError('the new log file is not complete, the old one was kept')
        while at and at <= tail:
            j.seek(at); kind, size = struct.unpack('<B7xQ', j.read(16))
            if size < 16: raise ValueError('the new log file is damaged, the old one was kept')
            if kind == 3: j.write(struct.pack('<Q', int(part[n]['i'], 16))); n += 1
            at += size + 7 & ~7
        j.seek(72); j.write(bytes.fromhex(ids.pop())); j.seek(160); j.write(struct.pack('<QQ', int(part[-1]['i'], 16), int(part[0]['i'], 16)))

def rewrite(f, hits):
    d = os.path.join(os.path.dirname(os.path.dirname(f)), '.pfc200-new'); os.makedirs(d, 0o700, exist_ok=True); new = f'{d}/new.journal'
    if shutil.disk_usage(d).free < os.path.getsize(f) + (32 << 20): raise ValueError('not enough free space to write the log again')
    try:
        src = subprocess.Popen(['journalctl', f'--file={f}', '-q', '--no-pager', '-a', '-o', 'export'], stdout=subprocess.PIPE)
        dst = subprocess.Popen([IMPORT, '-o', new, '-'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE); gone, kept = 0, []
        try:
            for c, raw in entries(src.stdout):
                if hash(c) in hits: gone += 1
                else: kept.append(c); dst.stdin.write(raw)
        except BrokenPipeError: pass
        finally:
            src.stdout.close(); src.wait(); err = dst.communicate()[1].decode(errors='replace')
        if src.returncode or dst.returncode: raise ValueError('the log could not be written again, nothing was deleted from this part: ' + (err.strip().split('\n')[-1] or 'reading failed'))
        if kept:
            renumber(new, kept)
            if list(matching([f'--file={new}'], [])) != kept: raise ValueError('the new log file is not complete, the old one was kept')
            s = os.stat(f); shutil.copystat(f, new); os.chown(new, s.st_uid, s.st_gid); fd = os.open(new, os.O_RDONLY); os.fsync(fd); os.close(fd); os.replace(new, f)
        else: os.unlink(f)
        return gone
    finally: shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':          # its own process with low priority: this takes minutes with a large log
    os.nice(15)
    try: print(clear(json.loads(sys.argv[1])))
    except (OSError, ValueError, subprocess.SubprocessError) as e: sys.exit(str(e))
