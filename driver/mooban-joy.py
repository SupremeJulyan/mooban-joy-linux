#!/usr/bin/env python3
import dbus, dbus.mainloop.glib, time, sys, re, random, signal, subprocess
from gi.repository import GLib
import evdev
from evdev import UInput, AbsInfo, ecodes as e

HALVES = {
    'L': ('98:B6:ED:75:23:32', '/org/bluez/hci0/dev_98_B6_ED_75_23_32'),
    'R': ('98:B6:ED:29:9A:5F', '/org/bluez/hci0/dev_98_B6_ED_29_9A_5F'),
}
ADAPTER = '/org/bluez/hci0'

dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SystemBus()
ctx = GLib.MainContext.default()

def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)

def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.002)

# ---------- KeyLinker framing codec ----------
checksum_table = [
0, 121, 242, 139, 51, 74, 193, 184, 102, 31, 148, 237, 85, 44, 167, 222,
204, 181, 62, 71, 255, 134, 13, 116, 170, 211, 88, 33, 153, 224, 107, 18,
79, 54, 189, 196, 124, 5, 142, 247, 41, 80, 219, 162, 26, 99, 232, 145,
131, 250, 113, 8, 176, 201, 66, 59, 229, 156, 23, 110, 214, 175, 36, 93,
158, 231, 108, 21, 173, 212, 95, 38, 248, 129, 10, 115, 203, 178, 57, 64,
82, 43, 160, 217, 97, 24, 147, 234, 52, 77, 198, 191, 7, 126, 245, 140,
209, 168, 35, 90, 226, 155, 16, 105, 183, 206, 69, 60, 132, 253, 118, 15,
29, 100, 239, 150, 46, 87, 220, 165, 123, 2, 137, 240, 72, 49, 186, 195,
235, 146, 25, 96, 216, 161, 42, 83, 141, 244, 127, 6, 190, 199, 76, 53,
39, 94, 213, 172, 20, 109, 230, 159, 65, 56, 179, 202, 114, 11, 128, 249,
164, 221, 86, 47, 151, 238, 101, 28, 194, 187, 48, 73, 241, 136, 3, 122,
104, 17, 154, 227, 91, 34, 169, 208, 14, 119, 252, 133, 61, 68, 207, 182,
117, 12, 135, 254, 70, 63, 180, 205, 19, 106, 225, 152, 32, 89, 210, 171,
185, 192, 75, 50, 138, 243, 120, 1, 223, 166, 45, 84, 236, 149, 30, 103,
58, 67, 200, 177, 9, 112, 251, 130, 92, 37, 174, 215, 111, 22, 157, 228,
246, 143, 4, 125, 197, 188, 55, 78, 144, 233, 98, 27, 163, 218, 81, 40]
frame_mask_a = [51, 99, 157, 121, 242, 219, 162, 26, 170, 33, 139, 232, 116, 211, 88]
frame_mask_b = [161, 82, 213, 163, 245, 137, 246, 143, 240, 157, 72, 147, 234, 52, 49, 186, 195, 77, 198, 235,
73, 96, 216, 163, 218, 42, 83, 141, 244, 97, 24, 191, 174, 215, 111, 81, 228, 160, 217, 146]
def _at(t, i): return t[i] if 0 <= i < len(t) else 0
def _checksum(body):
    v = 0
    for b in body: v = checksum_table[v ^ b]
    return v
def encrypt(inp):
    n = len(inp); out = [0] * n
    b2, b3 = inp[2], inp[3]; s = (b2 + b3) & 0xff
    out[0] = inp[0] ^ ((s - 154) & 0xff)
    out[1] = inp[1] ^ ((s + 155) & 0xff)
    out[2] = ((b2 - 173) & 0xff) ^ b3
    out[3] = ((b3 + 191) & 0xff) ^ 219
    for i in range(4, n - 1): out[i] = inp[i] ^ ((s - _at(frame_mask_a, i - 4)) & 0xff)
    out[n - 1] = inp[n - 1]
    off = (out[3] & 2) * 10
    for i in range(n): out[i] ^= _at(frame_mask_b, off + i)
    return bytes(out)
def decrypt(inp):
    n = len(inp)
    if n < 5: return bytes(inp)
    out = [0] * n
    off = 20 if ((inp[3] ^ frame_mask_b[3]) & 2) != 0 else 0
    for i in range(n): out[i] = inp[i] ^ _at(frame_mask_b, off + i)
    b3 = ((out[3] ^ 219) - 191) & 0xff; out[3] = b3
    b2 = ((out[2] ^ b3) + 173) & 0xff; out[2] = b2
    s = (b2 + b3) & 0xff
    out[1] ^= (s + 155) & 0xff
    out[0] ^= (s - 154) & 0xff
    for i in range(4, n - 1): out[i] ^= (s - _at(frame_mask_a, i - 4)) & 0xff
    return bytes(out)
class Session:
    def __init__(self): self.seq = 0
    def next_seq(self):
        self.seq = (self.seq + 1) & 0xff
        if self.seq % 2 == 0: return (self.seq % 128) + 128
        return self.seq % 128
    def build_simple(self, op, payload):
        r = random.randrange(256)
        body = bytes([op, (len(payload) + 5) & 0xff, self.next_seq(), r]) + bytes(payload)
        return body + bytes([_checksum(body)])

# ---------- virtual gamepad ----------
BTN_MAP = {
    0x01: e.BTN_SOUTH, 0x02: e.BTN_EAST, 0x03: e.BTN_NORTH, 0x04: e.BTN_WEST,
    0x05: e.BTN_TL, 0x06: e.BTN_TR, 0x09: e.BTN_SELECT, 0x0a: e.BTN_START,
    0x0b: e.BTN_THUMBL, 0x0c: e.BTN_THUMBR, 0x11: e.BTN_MODE,
    0x5d: e.BTN_SELECT, 0x5e: e.BTN_START,
}
DPAD = {0x0d: 0, 0x0e: 0, 0x0f: 0, 0x10: 0}
TRIGGERS = {0x07: e.BTN_TL2, 0x08: e.BTN_TR2}

class VirtualPad:
    def __init__(self):
        caps = {
            e.EV_KEY: sorted(set(BTN_MAP.values()) | set(TRIGGERS.values())),
            e.EV_ABS: [
                (e.ABS_X, AbsInfo(0, -32768, 32767, 0, 0, 0)),
                (e.ABS_Y, AbsInfo(0, -32768, 32767, 0, 0, 0)),
                (e.ABS_RX, AbsInfo(0, -32768, 32767, 0, 0, 0)),
                (e.ABS_RY, AbsInfo(0, -32768, 32767, 0, 0, 0)),
                (e.ABS_HAT0X, AbsInfo(0, -1, 1, 0, 0, 0)),
                (e.ABS_HAT0Y, AbsInfo(0, -1, 1, 0, 0, 0)),
            ],
        }
        self.ui = UInput(caps, name='Mooban Wireless Joypad Controller',
                         bustype=e.BUS_USB, vendor=0x057e, product=0x2006, version=0x0100)
        self.buttons = set(); self.hatx = self.haty = 0
        self.lx = self.ly = self.rx = self.ry = 0
        self.dpad = set()
    def key(self, code, pressed):
        if pressed:
            if code in self.buttons: return
            self.buttons.add(code); self.ui.write(e.EV_KEY, code, 1)
        else:
            if code not in self.buttons: return
            self.buttons.discard(code); self.ui.write(e.EV_KEY, code, 0)
        self.ui.syn()
    def abs(self, code, val, attr):
        if getattr(self, attr) == val: return
        setattr(self, attr, val); self.ui.write(e.EV_ABS, code, val); self.ui.syn()
    def dpad_event(self, cid, pressed):
        if pressed: self.dpad.add(cid)
        else: self.dpad.discard(cid)
        x = (1 if 0x0f in self.dpad else 0) - (1 if 0x10 in self.dpad else 0)
        y = (1 if 0x0d in self.dpad else 0) - (1 if 0x0e in self.dpad else 0)
        if x != self.hatx:
            self.hatx = x; self.ui.write(e.EV_ABS, e.ABS_HAT0X, x); self.ui.syn()
        if y != self.haty:
            self.haty = y; self.ui.write(e.EV_ABS, e.ABS_HAT0Y, y); self.ui.syn()
    def reset(self):
        for code in list(self.buttons): self.ui.write(e.EV_KEY, code, 0)
        self.buttons.clear(); self.dpad.clear(); self.hatx = self.haty = 0
        for code in (e.ABS_HAT0X, e.ABS_HAT0Y, e.ABS_X, e.ABS_Y, e.ABS_RX, e.ABS_RY):
            self.ui.write(e.EV_ABS, code, 0)
        self.lx = self.ly = self.rx = self.ry = 0
        self.ui.syn()
    def close(self):
        try: self.reset(); self.ui.close()
        except Exception: pass

def stick_val(raw):
    v = (raw - 128) * 256
    return -32768 if v < -32768 else (32767 if v > 32767 else v)

def parse_1f(payload, pad):
    if len(payload) < 2 or payload[0] != len(payload) - 1: return
    data = payload[1:]; i = 0
    while i + 1 < len(data):
        state = data[i]; cid = data[i + 1]
        if cid in (0x12, 0x13):
            if i + 6 > len(data): break
            val = data[i + 2:i + 6]
            x = stick_val(val[0]); y = stick_val(val[1])
            if cid == 0x12: pad.abs(e.ABS_X, x, 'lx'); pad.abs(e.ABS_Y, y, 'ly')
            else: pad.abs(e.ABS_RX, x, 'rx'); pad.abs(e.ABS_RY, y, 'ry')
            i += 6
        elif cid in (0x07, 0x08):
            if i + 4 > len(data): break
            val = data[i + 2] | (data[i + 3] << 8)
            pad.key(TRIGGERS[cid], bool(state) or val > 127)
            i += 4
        else:
            if cid in DPAD: pad.dpad_event(cid, bool(state))
            elif cid in BTN_MAP: pad.key(BTN_MAP[cid], bool(state))
            i += 2

def prop(path, iface, name):
    return dbus.Interface(bus.get_object('org.bluez', path), 'org.freedesktop.DBus.Properties').Get(iface, name)
def set_prop(path, iface, name, val):
    dbus.Interface(bus.get_object('org.bluez', path), 'org.freedesktop.DBus.Properties').Set(iface, name, val)
def get_mgr():
    return dbus.Interface(bus.get_object('org.bluez', '/'), 'org.freedesktop.DBus.ObjectManager').GetManagedObjects()

class Half:
    def __init__(self, key, mac, base, pad):
        self.key = key; self.mac = mac; self.base = base; self.pad = pad
        self.reset()
        self.registered_path = None
        self.connect_last = 0
        self.connect_initialized = False
        self.first_frame_logged = False
        self.last_seen = 0.0
        self.last_rssi = None
        self.connect_proc = None
        self.last_rssi_poll = 0.0
        bus.add_signal_receiver(self.on_dev_props, signal_name='PropertiesChanged',
                                dbus_interface='org.freedesktop.DBus.Properties', path=self.base)
    def reset(self):
        self.connected = False; self.resolved = False; self.notify_ready = False
        self.stream_started = False; self.handshake_sent = 0.0
        self.sess = Session(); self.last_check = 0.0; self.last_poll = 0.0
        self.connect_initialized = False
        self.last_seen = 0.0; self.last_rssi = None
        self.connected_at = 0.0
        if getattr(self, 'connect_proc', None) is not None:
            try: self.connect_proc.kill(); self.connect_proc.wait()
            except Exception: pass
            self.connect_proc = None
        self.write_path = self.base + '/service0005/char0006'
        self.notify_path = self.base + '/service0005/char0008'
    def handle_value(self, iface, changed, invalidated):
        if iface != 'org.bluez.GattCharacteristic1' or 'Value' not in changed: return
        v = bytes(changed['Value'])
        if len(v) < 5: return
        p = decrypt(v)
        if not p or p[0] != 0x1f: return
        if not self.first_frame_logged:
            self.first_frame_logged = True; log(self.key, 'input stream alive')
        try: parse_1f(p[4:-1], self.pad)
        except Exception as ex: log(self.key, 'parse err', ex)
    def register_notify_path(self, path):
        if self.registered_path == path: return
        bus.add_signal_receiver(self.handle_value, signal_name='PropertiesChanged',
                                dbus_interface='org.freedesktop.DBus.Properties', path=path)
        self.registered_path = path
    def write_char(self, data):
        arr = dbus.Array([dbus.Byte(b) for b in data], signature='y')
        opts = dbus.Dictionary({}, signature='sv')
        bus.get_object('org.bluez', self.write_path, introspect=False).get_dbus_method(
            'WriteValue', 'org.bluez.GattCharacteristic1')(arr, opts, timeout=2)
    def send(self, op, payload):
        self.write_char(encrypt(self.sess.build_simple(op, payload)))
    def on_dev_props(self, iface, changed, invalidated):
        if iface == 'org.bluez.Device1':
            try:
                if 'RSSI' in changed and changed['RSSI'] is not None:
                    self.last_seen = time.time()
                if 'AdvertisingFlags' in changed:
                    self.last_seen = time.time()
            except Exception:
                pass
    def start_connect(self):
        if self.connect_proc is not None:
            return
        self.connect_last = time.time()
        try:
            self.connect_proc = subprocess.Popen(
                ['busctl', 'call', 'org.bluez', self.base, 'org.bluez.Bearer.LE1', 'Connect'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except Exception as ex:
            self.connect_proc = None
            log(self.key, 'connect spawn err', ex)
    def force_disconnect(self):
        try:
            iface = dbus.Interface(bus.get_object('org.bluez', self.base, introspect=False), 'org.bluez.Bearer.LE1')
            iface.Disconnect(timeout=2)
        except Exception: pass

def main():
    pad = VirtualPad()
    halves = [Half(k, v[0], v[1], pad) for k, v in HALVES.items()]
    def on_iface_added(path, ifaces):
        for h in halves:
            if path == h.base and 'org.bluez.Device1' in ifaces:
                h.last_seen = time.time()
    bus.add_signal_receiver(on_iface_added, signal_name='InterfacesAdded',
                            dbus_interface='org.freedesktop.DBus.ObjectManager')
    stop = False
    def on_term(sig, frame):
        nonlocal stop; stop = True
    signal.signal(signal.SIGTERM, on_term); signal.signal(signal.SIGINT, on_term)
    log('Mooban Joy daemon starting (L + R)')
    def get_adapter():
        return dbus.Interface(bus.get_object('org.bluez', ADAPTER), 'org.bluez.Adapter1')
    discovery_on = False
    last_disc_try = 0.0
    last_mgr = 0.0; managed = {}
    last_disc_check = 0.0
    while not stop:
        pump(0.02)
        now = time.time()
        if now - last_mgr > 0.2:
            try: managed = get_mgr()
            except Exception: managed = {}
            last_mgr = now
        any_connected = any(h.connected for h in halves)
        any_missing = any(not h.connected for h in halves)
        if any_missing:
            try:
                powered = bool(prop(ADAPTER, 'org.bluez.Adapter1', 'Powered'))
            except Exception:
                powered = False
            if not powered:
                discovery_on = False
            elif not discovery_on and now - last_disc_try > 1.0:
                last_disc_try = now
                try:
                    get_adapter().SetDiscoveryFilter(dbus.Dictionary({'Transport': dbus.String('le')}, signature='sv'))
                except Exception: pass
                try:
                    get_adapter().StartDiscovery(); discovery_on = True
                except Exception as ex:
                    msg = str(ex)
                    if 'InProgress' in msg or 'Already' in msg:
                        discovery_on = True
                    else:
                        discovery_on = False
                        log('discovery start err', msg)
        elif discovery_on:
            try: get_adapter().StopDiscovery()
            except Exception: pass
            discovery_on = False
        for h in halves:
            if not h.connected:
                present = (h.base in managed and 'org.bluez.Device1' in managed[h.base])
                if h.connect_proc is not None:
                    rc = h.connect_proc.poll()
                    if rc is not None:
                        out = h.connect_proc.stdout.read().strip()
                        err = h.connect_proc.stderr.read().strip()
                        h.connect_proc = None
                        txt = out + ' ' + err
                        if rc != 0 and 'Already Connected' not in txt and 'AlreadyConnected' not in txt:
                            log(h.key, 'connect result:', out or err)
                    elif now - h.connect_last > 12:
                        try: h.connect_proc.kill(); h.connect_proc.wait()
                        except Exception: pass
                        h.connect_proc = None
                        log(h.key, 'connect timeout')
                if not present:
                    continue
                if now - h.last_check > 0.5:
                    h.last_check = now
                    try:
                        if prop(h.base, 'org.bluez.Device1', 'Connected'):
                            h.connected = True
                            h.connected_at = time.time()
                            h.resolved = False; h.notify_ready = False; h.stream_started = False
                            h.sess = Session(); h.first_frame_logged = False
                            log(h.key, 'BLE connected')
                            continue
                    except Exception: pass
                    try:
                        rssi = prop(h.base, 'org.bluez.Device1', 'RSSI')
                        if h.last_rssi is None:
                            h.last_rssi = rssi
                        elif rssi != h.last_rssi:
                            h.last_rssi = rssi; h.last_seen = now
                    except Exception:
                        h.last_rssi = None
                if not h.connect_initialized:
                    try:
                        set_prop(h.base, 'org.bluez.Device1', 'Trusted', dbus.Boolean(False))
                    except Exception: pass
                    try:
                        set_prop(h.base, 'org.bluez.Device1', 'PreferredBearer', dbus.String('le'))
                    except Exception: pass
                    h.connect_initialized = True
                if h.connect_proc is None and (now - h.last_seen) < 3.0 and now - h.connect_last > 1.0:
                    h.start_connect()
                continue
            h.connect_initialized = False
            # connected: check alive
            if now - h.last_check > 0.5:
                h.last_check = now
                try:
                    alive = bool(prop(h.base, 'org.bluez.Device1', 'Connected'))
                except Exception:
                    alive = False
                if not alive:
                    fast = (now - h.connected_at) < 3.0
                    log(h.key, 'disconnected' + (' (fast retry)' if fast else ''))
                    h.reset(); pad.reset()
                    if fast:
                        h.last_seen = time.time(); h.connect_last = 0.0
                    continue
            if not h.notify_ready:
                try:
                    resolved = bool(prop(h.base, 'org.bluez.Device1', 'ServicesResolved'))
                except Exception:
                    resolved = False
                if not resolved:
                    continue
                chars = {}
                for path, ifaces in managed.items():
                    if path.startswith(h.base + '/') and 'org.bluez.GattCharacteristic1' in ifaces:
                        chars[str(ifaces['org.bluez.GattCharacteristic1']['UUID'])] = path
                write_p = chars.get('d7f010e1-660d-46e9-96c3-19c4148bdab5')
                notify_p = chars.get('d7f010e2-660d-46e9-96c3-19c4148bdab5')
                if not write_p or not notify_p:
                    continue
                h.write_path = write_p; h.notify_path = notify_p
                try:
                    h.register_notify_path(notify_p)
                    bus.get_object('org.bluez', notify_p, introspect=False).get_dbus_method(
                        'StartNotify', 'org.bluez.GattCharacteristic1')()
                    h.notify_ready = True
                    h.sess = Session()
                    h.send(0x16, [0x03, 0xdf, 0xa9, 0x01])
                    h.handshake_sent = time.time()
                    log(h.key, 'notify subscribed, handshake sent')
                except Exception as ex:
                    log(h.key, 'notify setup err', ex)
                    try: h.force_disconnect()
                    except Exception: pass
                    h.reset(); pad.reset()
                continue
            if not h.stream_started:
                if now - h.handshake_sent > 0.35:
                    try:
                        h.send(0x1b, [0x02, 0xdf, 0xab])
                        h.stream_started = True; h.last_poll = now
                        log(h.key, 'input stream started')
                    except Exception as ex:
                        log(h.key, 'start stream err', ex)
                        try: h.force_disconnect()
                        except Exception: pass
                        h.reset(); pad.reset()
                continue
            if now - h.last_poll > 0.1:
                h.last_poll = now
                try:
                    h.send(0x1d, [0x05, 0xdf, 0xab, 0x00, 0x0a, 0x00])
                except Exception as ex:
                    log(h.key, 'poll err', ex)
                    try: h.force_disconnect()
                    except Exception: pass
                    h.reset(); pad.reset()
    try:
        get_adapter().StopDiscovery()
    except Exception: pass
    pad.close()
    log('daemon stopped')

if __name__ == '__main__':
    try:
        main()
    finally:
        pass
