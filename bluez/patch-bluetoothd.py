#!/usr/bin/env python3
"""
Binary-patch BlueZ bluetoothd 5.88 (Fedora fc44, aarch64) so that an
unpaired device is NOT disconnected when bonding fails with
MGMT_STATUS_AUTH_FAILED (status 0x05).

This is the binary equivalent of the source change:

    - if (status == MGMT_STATUS_AUTH_FAILED)
    + if (status == MGMT_STATUS_AUTH_FAILED && (bonding || state->paired))

For Mooban/Joy-Con-clone halves, the controller sends an SMP Security
Request on connect and then expects the host to reject pairing. BlueZ
reports that as an authentication failure and disconnects the link,
which makes the halves drop once and reconnect slowly. Patching the
conditional branch removes that drop.

Usage:
    sudo python3 patch-bluetoothd.py /usr/libexec/bluetooth/bluetoothd \
        /var/usrlocal/libexec/bluetoothd-mooban
"""
import shutil, sys

# file offset == virtual address for the .text section of this build
PATCH_OFF = 0xC69CC
ORIG = bytes.fromhex("20050054")   # b.eq 0xc6a70  (status == 0x05)
NOP  = bytes.fromhex("1f2003d5")   # nop

def main():
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    src, dst = sys.argv[1], sys.argv[2]
    shutil.copy2(src, dst)
    data = bytearray(open(dst, "rb").read())
    got = bytes(data[PATCH_OFF:PATCH_OFF + 4])
    if got == NOP:
        print("already patched")
        return
    if got != ORIG:
        raise SystemExit(
            f"unexpected bytes at 0x{PATCH_OFF:x}: {got.hex()} "
            "(this script targets bluez-5.88-1.fc44.aarch64)")
    data[PATCH_OFF:PATCH_OFF + 4] = NOP
    open(dst, "wb").write(data)
    print(f"patched {dst} at file offset 0x{PATCH_OFF:x}")

if __name__ == "__main__":
    main()
