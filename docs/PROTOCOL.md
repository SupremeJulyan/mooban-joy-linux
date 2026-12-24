# Protocol notes

## BLE identity

- Vendor company ID: `0x6C42`, manufacturer data `75 65` (`ue`)
- Names: `BLE_Joy_L-<last6>` / `BLE_Joy_R-<last6>`
- Public address, LE-only in practice. Both halves also create BR/EDR bearer
  objects in BlueZ, but BR/EDR Connect/Pair ends in `Page Timeout`.

## GATT services

| Service | Characteristics | Purpose |
|---|---|---|
| `d7f010e0-660d-46e9-96c3-19c4148bdab5` | `d7f010e1` write, `d7f010e2` notify | KeyLinker config + live input stream |
| `0000ff12-0000-1000-8000-00805f9b34fb` | `ff13` write, `ff14` notify, `ff15` read/write-without-response | vendor service (unused) |

CCCD handles: char0008 (`d7f010e2`) descriptor `00002902`.

## KeyLinker framing (`d7f010e1` / `d7f010e2`)

Plain frame:

```text
[opcode 1B][len 1B = payload_len + 5][seq 1B][rand 1B][payload...][checksum 1B]
```

- `checksum` is the xor-indexed folding table from `golinker/codec.go`
- on-air bytes are obfuscated by the XOR transform also in `golinker/codec.go`
- seq alternates bit 7: `seq = n % 128 | ((n % 2 == 0) ? 0x80 : 0)`
- responses arrive on `d7f010e2` wrapped with opcode `0x19` and echo `seq`

Session used by the driver:

1. StartNotify on `d7f010e2`
2. `0x16 [03 DF A9 01]` handshake
3. wait ~0.35 s
4. `0x1B [02 DF AB]` start live stream
5. poll `0x1D [05 DF AB 00 0A 00]` every ~110 ms while connected

## Live input frames (opcode `0x1F`)

Notifications are decrypted KeyLinker frames. After the 4-byte frame header,
the payload is:

```text
[len][event...]
```

Each event starts with `[state][id]`:

| id | extra bytes | meaning |
|---|---|---|
| `0x01..0x04` | 0 | face buttons A, B, X, Y |
| `0x05` | 0 | L1 / L |
| `0x06` | 0 | R1 / R |
| `0x07` | 2 (LE u16) | L2 / ZL analog value (0..255) |
| `0x08` | 2 (LE u16) | R2 / ZR analog value |
| `0x09`, `0x5d` | 0 | Minus / Select |
| `0x0a`, `0x5e` | 0 | Plus / Start |
| `0x0b` | 0 | L3 |
| `0x0c` | 0 | R3 |
| `0x0d` | 0 | D-pad Down |
| `0x0e` | 0 | D-pad Up |
| `0x0f` | 0 | D-pad Right |
| `0x10` | 0 | D-pad Left |
| `0x11` | 0 | Home / Mode |
| `0x12` | 4 ([x,y,x,y]) | left stick, 8-bit x/y, center 0x80 |
| `0x13` | 4 ([x,y,x,y]) | right stick, 8-bit x/y, center 0x80 |

`state` is 1 on press/active, 0 on release. Stick values map to Linux
`ABS_X/Y/RX/RY` by `(raw - 128) * 256` clamped to `[-32768, 32767]`.

Example idle frames captured from the left half:

```text
1f 0c .. 0c 00 12 80 80 80 80 00 13 80 80 80 80   both sticks centered
1f 06 .. 06 01 12 80 71 80 71                     left stick moved
1f 0a .. 0a 01 07 ff 00 01 12 ff 84 ff 84         L2=255 + stick
```

## BlueZ bearer notes

`Device1.Pair()` picks the BR/EDR bearer for these dual-mode-advertised
devices and fails with `Page Timeout` unless the experimental
`PreferredBearer` property is available (`bluetoothd -E`). Even with
`PreferredBearer = le`, normal Pair is not usable: the halves answer with
`AuthenticationCanceled` and drop. Direct `org.bluez.Bearer.LE1.Connect()`
works; the daemon uses that.
