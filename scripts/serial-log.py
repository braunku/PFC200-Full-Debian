#!/usr/bin/env python3
"""Record the service port. Only listens, never sends. serial-log.py LOGFILE [seconds]"""
import serial, sys, time
end = time.time() + float(sys.argv[2]) if len(sys.argv) > 2 else None
s = serial.Serial('/dev/ttyUSB0', 115200, timeout=0.5)
with open(sys.argv[1], 'ab', buffering=0) as f:
    new = True
    while not end or time.time() < end:
        for c in s.read(4096).splitlines(keepends=True):
            if new: f.write(time.strftime('[%H:%M:%S] ').encode())
            f.write(c); new = c.endswith((b'\n', b'\r'))
