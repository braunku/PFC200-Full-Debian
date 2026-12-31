import sys, kbus
b = kbus.KBus()
print('modules', b.count, 'bytes', b.size, 'mux', b.mux, 'bits/kind', b.modules())
print('all off', b.hold(0.5), b.status())
try:
    for lap in range(int(sys.argv[1])):
        for ch in range(8):
            b.out[0] = 1 << ch
            n, r = b.hold(0.5)
            if lap == 0: print('channel', ch + 1, 'cycles', n, 'returned', r.hex(), 'status', b.status()[:9])
    b.out[0] = 0xff; print('all on', b.hold(2), b.status())
finally:
    b.out[:] = bytes(b.size); print('all off', b.hold(0.5), b.status())
