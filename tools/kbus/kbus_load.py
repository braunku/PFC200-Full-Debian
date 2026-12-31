#!/usr/bin/python3
"""Load the KBUS co-processor's program into its RAM through the chip's serial boot loader."""
import functools, operator, os, select, sys, termios, time, tty

SYS = '/sys/class/wago/system/'
B1, B2 = termios.B19200, termios.B115200

def main(folder):
    l1, l2, l3 = (open(f'{folder}/XE164L{i}.bin', 'rb').read() for i in (1, 2, 3))
    port = '/dev/' + open(SYS + 'kbus_tty_device_name').read().strip()
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
    tty.setraw(fd)

    def speed(b):
        termios.tcdrain(fd); time.sleep(0.02)
        a = termios.tcgetattr(fd)
        a[2] = (a[2] & ~termios.CSTOPB & ~termios.PARENB) | termios.CLOCAL | termios.CREAD | termios.CS8
        a[4] = a[5] = b
        termios.tcsetattr(fd, termios.TCSANOW, a)
    def send(d):
        while d: d = d[os.write(fd, d):]
    def expect(what, n=1, timeout=10):
        got = b''; end = time.monotonic() + timeout
        while len(got) < n and select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
            got += os.read(fd, n - len(got))
        print(f'{what}: {got.hex() or "no answer"}')
        return got

    speed(B1)
    with open(SYS + 'kbus_trig_reset', 'w') as f: f.write('1')
    time.sleep(0.05); termios.tcflush(fd, termios.TCIOFLUSH)
    for _ in range(3):
        send(b'\0')
        r = expect('boot loader', timeout=1)
        if r: break
    if r != b'\xd5': sys.exit('unexpected boot loader answer, stopping')
    send(l1); send(l2)
    r = expect('stage 2')
    size = len(l3).to_bytes(4, 'big')
    if r == b'\xa1':
        speed(B2)
        send(size)
        if expect('size echo', 4) != size: sys.exit('size not confirmed, stopping')
        send(l3); send(bytes([functools.reduce(operator.xor, l3)]))
        if expect('checksum') != b'\x81': sys.exit('checksum refused, stopping')
        speed(B1)
    elif r == b'\xa0':
        send(size); send(l3)
    else: sys.exit('unexpected stage 2 answer, stopping')
    if expect('program start', timeout=20) != b'\x42': sys.exit('program did not start')
    print('KBUS program running')

main(sys.argv[1])
