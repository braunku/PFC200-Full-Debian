"""Front panel: RUN/STOP switch, RST button and the LEDs. Used by pfc200-iod, which is the only program that writes them.

A run state (RUN or STOP) sits on top of the switch. Mode "local": it follows the switch. Mode "remote": programs set it by
socket, Modbus, MQTT or OPC UA, and the switch position can only be read."""
import fcntl, os, subprocess, threading, time

EVENT = os.environ.get('PFC200_SWITCH', '/dev/input/by-path/platform-PAC-Operating-Mode-Switch-event')     # a normal file with a position is for tests
LEDS = os.environ.get('PFC200_LEDS', '/sys/class/leds')
FLAGS = os.environ.get('PFC200_PANEL_RUN', '/run/pfc200-panel')
NAMES = ('u1', 'u2', 'u3', 'u4', 'u5', 'u6', 'u7')
COLOURS = ('off', 'green', 'red', 'orange')                      # + "-blink"; as a number: 0 to 3, + 4 for blinking
POSITIONS = ('unknown', 'run', 'stop', 'reset')
UNITS = {'opcua': 'pfc200-opcua', 'mqtt': 'pfc200-mqtt', 'data': 'pfc200-data', 'broker': 'mosquitto'}
GATES = ('outputs', 'modbus', 'rtu', 'eip', *UNITS)              # what the switch can stop
EVIOCGSW, EVIOCGKEY = 0x8008451b, 0x80084518                     # _IOR('E', 0x1b / 0x18, 8 bytes)


def colour(v):
    """'red', 'red-blink', 2, 6, true -> number"""
    if isinstance(v, bool): return int(v)
    if isinstance(v, int) and 0 <= v <= 7: return 0 if v == 4 else v
    if isinstance(v, str):
        name, _, blink = v.strip().lower().partition('-')
        if name in ('on', 'true'): name = 'green'
        if name == 'false': name = 'off'
        if name in COLOURS and blink in ('', 'blink'): return COLOURS.index(name) + (4 if blink and name != 'off' else 0)
    raise ValueError('an LED can be off, green, red or orange, with -blink added to flash')
def colour_name(n): return COLOURS[n & 3] + ('-blink' if n & 4 else '')


class Leds(threading.Thread):
    """Writes LED states. The LEDs are on a slow bus, so only changes are written, and in a thread of their own."""
    def __init__(self):
        super().__init__(daemon=True); self.want, self.have, self.wake, self.stop, self.ready = {}, {}, threading.Event(), False, set()
    def set(self, name, value):
        if self.want.get(name) != value: self.want[name] = value; self.wake.set()
    def run(self):
        while True:
            now = dict(self.want); blink = any(v & 4 for v in now.values()); on = int(time.monotonic() * 2) & 1
            for name, v in now.items():
                v = (v & 3 if on else 0) if v & 4 else v
                for bit, c in ((1, 'green'), (2, 'red')): self.write(f'{name}-{c}', int(bool(v & bit)))
            if self.stop: return
            self.wake.wait(0.5 - time.monotonic() % 0.5 + 0.01 if blink else None); self.wake.clear()
    def write(self, led, on):
        if self.have.get(led) == on: return
        d = f'{LEDS}/pca955x:{led}'
        try:
            if led not in self.ready:
                with open(d + '/trigger', 'w') as f: f.write('none')
                self.ready.add(led)
            with open(d + '/brightness', 'w') as f: f.write('255' if on else '0')
            self.have[led] = on
        except OSError: self.have[led] = on       # no such LED on this controller
    def close(self):
        for n in self.want: self.want[n] = 0
        self.stop = True; self.wake.set(); self.join(2)


class Panel:
    def __init__(self, config, changed):
        """config: dict with switch, gate and leds; changed() is called when something starts or stops because of the switch"""
        self.config, self.changed = config, changed
        self.position, self.rst, self.last, self.fd = 'unknown', False, None, None
        self.values = dict.fromkeys(NAMES, 0); self.leds = Leds(); os.makedirs(FLAGS, exist_ok=True)
        try: self.fd = os.open(EVENT, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as e: print('no RUN/STOP switch:', e.strerror, flush=True)
        self.run = True
        try: self.run = open(f'{FLAGS}/remote-run').read() != '0'         # survives a restart of the service, not of the controller
        except OSError: pass
        for n in NAMES: self.leds.set(n, 0)
        self.read(); self.read(); self.leds.start(); self.show()

    # --- switch
    def sample(self):
        if self.fd is None: return 'unknown', False
        try:
            if os.path.isfile(EVENT):
                p, _, b = open(EVENT).read().strip().partition(' '); return p if p in POSITIONS else 'unknown', b == 'rst'
            sw, key = (int.from_bytes(fcntl.ioctl(self.fd, c, bytes(8)), 'little') for c in (EVIOCGSW, EVIOCGKEY))
        except OSError: return 'unknown', False
        # codes from the device tree: switch 1 = RUN, switch 2 = STOP, key 3 = RESET, key 4 = RST button
        return 'reset' if key >> 3 & 1 else 'run' if sw >> 1 & 1 else 'stop' if sw >> 2 & 1 else 'unknown', bool(key >> 4 & 1)

    def read(self):
        """Call regularly. Two equal readings count, so that a bouncing contact does not."""
        now = self.sample(); same = now == self.last; self.last = now
        if not same or now == (self.position, self.rst): return
        self.position, self.rst = now
        if self.config['switch'] == 'local' and self.position in ('run', 'stop'): self.set_run(self.position == 'run')

    def set_run(self, on):
        if on == self.run: return False
        self.run = on; print('RUN' if on else 'STOP', f"({self.config['switch']})", flush=True); self.keep(); self.show(); self.changed(); return True

    def keep(self):
        try:
            with open(f'{FLAGS}/remote-run', 'w') as f: f.write(str(int(self.run)))
        except OSError: pass

    def command(self, on):
        """RUN or STOP from a program"""
        if self.config['switch'] != 'remote': raise ValueError('the switch is in local mode, only the switch itself can change RUN and STOP')
        self.set_run(on)

    def mode_changed(self):
        if not (self.config['switch'] == 'local' and self.position in ('run', 'stop') and self.set_run(self.position == 'run')): self.changed()

    def blocked(self, what):
        """Does STOP hold this back? In remote mode only the outputs, so that a STOP by MQTT or Modbus cannot cut off the way to say RUN."""
        return not self.run and what in self.config['gate'] and (what == 'outputs' or self.config['switch'] == 'local')

    # --- LEDs
    def show(self): self.leds.set('run', 1 if self.run else 2)
    def set_leds(self, change, who):
        """who: 'web' or 'remote'"""
        if (who == 'web') != (self.config['leds'] == 'local'): raise ValueError('the LEDs are in ' + ('remote mode, only programs can set them' if who == 'web' else 'local mode, only the web page can set them'))
        new = {}
        for n, v in change.items():
            if n not in NAMES: raise ValueError(f'there is no LED {n}, use u1 to u7')
            new[n] = colour(v)
        self.values.update(new)
        for n, v in new.items(): self.leds.set(n, v)

    def status(self):
        return {'switch': {'position': self.position, 'mode': self.config['switch'], 'run': self.run, 'rst': self.rst, 'present': self.fd is not None, 'gate': self.config['gate'],
                           'blocked': [g for g in GATES if self.blocked(g)]},
                'leds': {'mode': self.config['leds'], **{n: colour_name(v) for n, v in self.values.items()}}}

    # --- other services
    def units(self):
        """Stop or start the services that the switch controls. The flag files keep them from starting at boot or by hand."""
        ctl = lambda *a: subprocess.run(['systemctl', *a], capture_output=True, text=True, timeout=30).stdout.strip()
        for g, unit in UNITS.items():
            flag = f'{FLAGS}/stopped-{unit}'; was = os.path.exists(flag); now = self.blocked(g)
            if now:
                active = ctl('is-active', unit) in ('active', 'activating', 'reloading')
                if not was or active:
                    with open(flag, 'w') as f: f.write('active' if active else '')
                if active: ctl('--no-block', 'stop', unit)
            elif was:
                again = open(flag).read() == 'active'; os.unlink(flag)
                if again or ctl('is-enabled', unit) == 'enabled': ctl('--no-block', 'start', unit)

    def close(self):
        self.leds.close()
        if self.fd is not None: os.close(self.fd)
