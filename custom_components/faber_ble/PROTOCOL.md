# Faber ITC V3 — Bluetooth LE protocol (reverse engineered)

Source: decompiled official Android app `com.glendimplex.faber.faberitcv3` v8
(Xamarin / .NET assemblies `GFP_Controller.dll`, `GFP_UserApp.dll`). This
documents the **Honeywell / WiTronics "GFP" controller** used by the Faber
e-MatriX (BLE device name advertised as the fireplace's configured name, e.g.
`Open haard`). All code references below are to namespace
`WitTronics.Gfp.Controllers.Honeywell` unless noted.

> Safety: this drives a real fireplace. Treat every write as live. Test the
> crypto offline first, then read-only, then actuation.

## 1. GATT layout

All service/characteristic UUIDs are `4661XXXX-6265-5769-7454-726F6E696373`
where `XXXX` is the 16-bit id below (`GattTable.cs`). ASCII of the suffix is
`beWiTronics`.

| UUID id | Name | Use |
|---------|------|-----|
| `F000` / `F001` | GenericWt / Id | unencrypted, readable device id (`f5 00 01 82 …`) |
| `0000` / `0001` | EncryptionService / **Encryption** | handshake channel (write + notify) |
| `0200`..`0206` | GfpController | identification, config, RTC, errors |
| `0500`..`0504` | FireplaceCfg | config, maintenance, energy saving |
| `0600` / **`0601`** | FireplaceService / **FireplaceControl** | **on/off + flame** (read/write/notify) |
| `0600` / `0602` | FlameStatus | flame/ignition status (read/notify) |
| `0700`..`0703` | Room | climate / temperature |
| `0800`..`0802` | Effect | LED effects |
| `7000` / `7001` | RC / ControlStruct | remote control struct |
| `8000` / `8001` | VirtualCommChannel | tunnelled controller commands |

Data characteristics reject plain reads (`Read Not Permitted`) until a session
key is established. The `0601` payload is a 22-byte structure (below).

## 2. Cipher

Custom stream cipher over 32-bit words — **not** AES. Constants (`Encryption.cs`):

- `defaultKey    = 0x12345678`
- `defaultPrivateKey = 0xFABEEBAF`
- `sessionKey` — 32-bit, derived per connection (section 4).

`ROTR(v, n)` = 32-bit rotate right. All math is `uint32`.

### 2.1 Keystream — `EncryptByteArray(data, offset, priv, pub, rb)`

```
mask = pub ^ (rb<<24 | rb<<16 | rb<<8 | rb)
step = mask & 0x1F ; if step == 0: step = 1
k    = ROTR(priv, ((offset>>2)+1)*step % 32)
lane = offset & 3
for i, byte in enumerate(data):
    sh        = (3 - lane) << 3
    out[i]    = byte ^ ((k >> sh) ^ (mask >> sh)) & 0xFF
    lane += 1
    if lane == 4:
        lane = 0
        k = ROTR(k, step)
```

This function is its own inverse (pure XOR keystream), so the same routine both
encrypts and decrypts. In all application traffic `offset = 0`.

### 2.2 Packet framing — `Encrypt` / `Decrypt`

CRC is `XOR` of all bytes (`Shared.CalculateCrc`).

Encrypt(plaintext, useDefaultKey):
```
rb  = random byte
pub = defaultKey if useDefaultKey else sessionKey
frame = [0x00, rb] + plaintext + [crc]      # crc = XOR(0x00, rb, *plaintext)
body  = EncryptByteArray(plaintext + [crc], 0, defaultPrivateKey, pub, rb)
packet = [0x00, rb] + body                  # wire bytes
```

Decrypt(packet, useDefaultKey):
```
rb    = packet[1]
body  = EncryptByteArray(packet[2:], 0, defaultPrivateKey, pub, rb)
data, crc = body[:-1], body[-1]
valid = crc == XOR(packet[0], packet[1], *data)
```

Handshake traffic on the Encryption characteristic uses `useDefaultKey = true`;
all data characteristics (incl. `0601`) use the `sessionKey`.

## 3. Command envelope (Encryption characteristic `0001`)

Payload written to `0001` before framing/encryption (`DeviceEncryption.Write`):
```
[cmdHi, cmdLo, *args]         # 16-bit command id, big-endian
```
Responses arrive as a **notification** on `0001`, decrypted with the default
key. The response command id is request id + 1 (`BleActionCompleted` checks
`reqId == rspId - 1`). Relevant ids (`CommandId.cs`):

| id | name |
|----|------|
| `0x4430` (17456) | CMD_COMM_SECURITY_INCREASE |
| `0x4431` (17457) | CMD_COMM_SECURITY_INCREASE_RSP |
| `0x4432` (17458) | CMD_COMM_SECURITY_EXCHANGE |
| `0x4433` (17459) | CMD_COMM_SECURITY_EXCHANGE_RSP |
| `0x4130` (16688) | CTRL_COMM_PAIRED |

## 4. Handshake

### App identity (`Encryption.GetEncryptedAppId`, `AppKey`)
`AppId` is a random GUID generated once per install (`Settings.GetAppId` →
`Guid.NewGuid()`), persisted. From its 16 raw bytes `g`:
```
encAppId = EncryptByteArray(g[0:6], 0, u32be(g[6:10]), u32be(g[10:14]), 0)   # 6 bytes
AppKey   = u32be(encAppId[12:16]) = 0          # reads past the 6 bytes -> 0
```
`AppKey` is therefore constant `0`. The 6-byte `encAppId` is the client's
identity token sent to the fireplace. Generate 16 random bytes once and reuse
them forever (store alongside the control secret).

### Key transforms (on 32-bit control-secret halves)
```
EncryptKey(r, key): n = r & 0x1F or 1 ; return ROTR(key, n) ^ r
DecryptKey(r, key): n = r & 0x1F or 1 ; return ROTR(key ^ r, 32 - n)
EncryptControlSecret(s8, r): u32be halves -> EncryptKey(r, half) -> 8 bytes
DecryptControlSecret(s8, r): u32be halves -> DecryptKey(r, half) -> 8 bytes
```

### 4a. Pairing — once per client (fireplace must be in pairing mode)
`Encryption.PairRequest`:
```
rnd = random u32
-> CMD_COMM_SECURITY_EXCHANGE, args = u32be(rnd)
<- CMD_COMM_SECURITY_EXCHANGE_RSP: [id(2), _, flags(1), secret(8), …]
   paired = bit0 of flags
   plain  = DecryptControlSecret(secret, rnd)
   store   controlSecret = EncryptControlSecret(plain, AppKey=0)   # 8 bytes
```
Persist `controlSecret` (+ the 16 app-id bytes). If `paired` is false the
fireplace was not in pairing mode.

### 4b. Session — every connection (`Encryption.SessionSetup`)
```
rnd  = random u32
vals = zeros(20 + len(name))
vals[0:4]  = u32be(rnd)
vals[4]    = 1
vals[6:12] = encAppId                                   # 6 bytes
vals[12:20]= EncryptControlSecret(DecryptControlSecret(controlSecret, 0), rnd)
vals[20:]  = utf8(deviceName)[:32]                        # BLE adapter/app name
-> CMD_COMM_SECURITY_INCREASE, args = vals
<- CMD_COMM_SECURITY_INCREASE_RSP: [id(2), _, flags(1), key(4), …]
   paired     = bit0 of flags
   sessionKey = DecryptKey(rnd, u32be(key[0:4]))
```
After this, `sessionKey` decrypts/encrypts all data characteristics. If
`paired` is false, run 4a then reconnect/retry 4b.

Connection order (`Gfp.InitBleDevice` → `EncryptionSetup`): connect, discover,
subscribe to `0001`, `SessionSetup`; if not paired, `PairRequest`, then proceed.

## 5. FireplaceControl `0601` — on/off (+ flame)

22-byte plaintext (`FireplaceControl.Write`). Modes (`FireplaceMode`):
`Off=0, Standby=1, Manual=2, Pattern=3, Thermostat=4, Simulate=5, Reset=6`
(`Reset` is written as `0x3F`).

Read side (`GetMode`): `mode = readBuf[0] & 0x3F`; `controlDisabled = readBuf[0] & 0xC0`.

Key bytes when writing:

| idx | meaning |
|-----|---------|
| 0 | mode (`0`=Off, `2`=Manual/on; `0x3F`=Reset) |
| 1 | Manual: `0` if flame fields set, else `0xFF` |
| 4 | flame step value (gas: `0xFF`=max; duo remap 1→2, 2→253) |
| 5 | flame volume |
| 6 | flame shape |
| 7 | pattern id (gas, or electric sw < V0020) |
| 15 | remote configuration − 1 |
| 16 | `4` (default flame volume steps) |
| 17 | flame width steps |

**Off**: `buf[0]=0`, `buf[1..5]=0`, `buf[16]=4`.
**On (simple)**: `buf[0]=2`, `buf[1]=0xFF`, `buf[2..5]=0`, `buf[16]=4`.

Both start from a zeroed 22-byte buffer and carry over only bytes 6, 7, 15 and
17 from a fresh read of `0601`, as the app does. Verified on hardware
2026-12-21: on (mode 2, flame volume 23) and off (mode 0).

## 5a. Link layer (verified on hardware)

- No bonding or link encryption is needed. The fireplace refuses bonding
  (`AuthenticationFailed`) and the app never requests it.
- `0001` must be written with write-with-response.
- ATT `Write Not Permitted (0x03)` on `0001` was returned for packets encrypted
  with a wrong private key. It means the packet could not be decrypted, not that
  the link lacks permission.
- Pairing mode is advertised in manufacturer data `0x7731`, byte 4 (`1` = on).
- Once paired, sessions work without pairing mode.
- Use a calm connection interval (30-50 ms; 45 ms observed). Home Assistant's
  default is 7.5 ms, changed right after connecting. After such connections the
  fireplace stopped advertising, and once also ignored its own remote, until its
  power was cut. The exact cause is not proven. Ten connections at 45 ms, with
  pauses of 1 to 60 s, caused no problems.

## 6. Minimal client sequence
1. Connect BLE; subscribe to notifications on `0001`.
2. `SessionSetup` with stored `controlSecret` (empty first time).
3. If not paired: put fireplace in pairing mode, `PairRequest`, persist secret, redo `SessionSetup`.
4. Read `0601`, decrypt with `sessionKey`.
5. Write `0601`: byte0 = 0 (off) or 2 (on) → frame → encrypt → write.
6. Confirm via `0601`/`0602` notification + read.

See `protocol.py` (sections 2–5) and `client.py` (section 6) for the implementation.
