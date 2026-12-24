# Mooban Wireless Joypad Controller (BLE Joy-Con) Linux driver

Linux userspace driver for Mooban / 悟班 third-party Switch Joy-Con halves
(`BLE_Joy_L-*` / `BLE_Joy_R-*`, company ID `0x6C42`), plus notes and a
binary patch for the BlueZ issue that makes unpaired halves drop on connect.

## Operating system / compatibility

- **OS tested:** ArmadaOS-Freedom 20261122 (Fedora Atomic / ostree based, aarch64)
- **Kernel:** 7.2.6 (aarch64)
- **BlueZ:** 5.88 (`bluez-5.88-1.fc44.aarch64`)
- **Python:** 3.14 with `python3-dbus`, `python3-gobject`, `python3-evdev`
- **Display/desktop:** KDE Plasma (Bluetooth stack is desktop-independent)

Tested with:

- left half: `BLE_Joy_L-752332` (`98:B6:ED:75:23:32`)
- right half: `BLE_Joy_R-299A5F` (`98:B6:ED:29:9A:5F`)

## What it does

- scans LE, connects both halves over `org.bluez.Bearer.LE1` (classic BR/EDR
  pairing fails with `Page Timeout` on these devices)
- talks the KeyLinker BLE protocol (`d7f010e0...` service) to start the live
  input stream
- decodes buttons / sticks / triggers from `0x1F` notification frames
- exposes one standard virtual gamepad via `/dev/uinput`:
  **Mooban Wireless Joypad Controller** (Xbox-style axes, D-pad, all face and
  shoulder buttons)
- auto-reconnects after sleep / Bluetooth power-cycle, with a fast retry when
  a half is dropped on the very first connection

## Repository layout

```text
driver/mooban-joy.py                    userspace daemon (multi-half)
systemd/mooban-joy.service              systemd unit
systemd/bluetooth-service-experimental.conf  drop-in using patched bluetoothd -E
bluez/patch-bluetoothd.py               binary patch for bluez-5.88-1.fc44.aarch64
docs/PROCESS.md                         full troubleshooting / reverse-engineering log
docs/PROTOCOL.md                        BLE GATT + KeyLinker / 0x1F frame notes
install.sh / uninstall.sh
```

## Installation

Requirements: `python3`, `python3-dbus`, `python3-gobject`, `python3-evdev`,
`bluez`, `systemd`.

```bash
git clone https://github.com/SupremeJulyan/mooban-joy-linux
cd mooban-joy-linux
./install.sh
```

`install.sh` copies the driver to `/var/usrlocal/bin/mooban-joy.py` (because
`/usr` is read-only on ArmadaOS/Fedora Atomic), installs the unit, patches a
copy of `/usr/libexec/bluetooth/bluetoothd` to
`/var/usrlocal/libexec/bluetoothd-mooban`, points a systemd drop-in at it
with `-E`, and enables `mooban-joy.service`.

For your own controllers, replace the two MAC addresses in
`driver/mooban-joy.py` (`HALVES`) or parameterize them with your own
discovery code.

Check status:

```bash
systemctl status mooban-joy
journalctl -u mooban-joy -f
bluetoothctl devices Connected
grep -E 'Name=|Handlers=' /proc/bus/input/devices | tail
```

## Notes / limitations

- The controllers only expose the vendor/KeyLinker BLE interface (no standard
  HID `0x1812` service and no Switch 2 console identity), so a userspace GATT
  decoder is required.
- Right/left sticks are `0x12` / `0x13` in the stream; buttons use KeyLinker
  key codes (`0x01..0x10`, `0x5d/0x5e`, etc.).
- `bluez/patch-bluetoothd.py` is version/architecture specific
  (`bluez-5.88-1.fc44.aarch64`). On another BlueZ build, rebuild from source
  with the equivalent one-line change documented in `docs/PROCESS.md`.
- Not implemented: rumble, gyro/motion, player LEDs, capture/SL/SR extras.

See [docs/PROCESS.md](docs/PROCESS.md) for the full debugging story and
[docs/PROTOCOL.md](docs/PROTOCOL.md) for the wire format.
