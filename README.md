<div align="center">

# 🔊 sony-bravia-theatre-ble

**Local Bluetooth LE control of the Sony BRAVIA Theatre System 6 (HT-S60) — protocol notes, Python library and a Home Assistant integration skeleton.**

![status](https://img.shields.io/badge/status-experimental-orange)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![transport](https://img.shields.io/badge/transport-BLE%20GATT-8A2BE2)
![home assistant](https://img.shields.io/badge/Home%20Assistant-custom%20component-41BDF5)
![license](https://img.shields.io/badge/license-MIT-green)

</div>

---

Sony's soundbars are controlled from the phone with the **Sony | BRAVIA Connect** app. There is no network API for this model; the app talks to the bar over **Bluetooth Low Energy**. This repository documents that protocol (reverse-engineered for interoperability with hardware I own) and provides the building blocks to control the bar from **Home Assistant**, without the cloud and without the app.

> [!WARNING]
> Unofficial project, not affiliated with or endorsed by Sony. "Sony", "BRAVIA" and "BRAVIA Connect" are trademarks of Sony Group Corporation. No Sony code or binaries are included here, only independently written code and protocol notes. Use at your own risk.

## ✨ Status

| Area | State |
|---|---|
| BLE transport, GATT services & characteristics | ✅ confirmed (static analysis + live device) |
| Tandem framing, checksum, seq/ACK | ✅ confirmed (encoder matches the app byte for byte) |
| Application layer (protobuf states & commands) | ✅ confirmed from a real capture |
| Power · volume · mute · input | ✅ decoded |
| Sound field · voice mode · night mode · subwoofer & rear levels | ✅ decoded |
| Unsolicited state notifications (e.g. remote control volume) | ✅ confirmed |
| Controlling the bar from a client other than the phone | ✅ **works**: Mac bonded with Just Works, read state, set volume, got notifications |
| Home Assistant integration | 🧪 skeleton (discovery, config flow, `media_player`) |

## 🧭 How it works

```mermaid
flowchart LR
    A[Client<br/>Python / Home Assistant] -- "write 5b833c66" --> B((BRAVIA Theatre<br/>System 6))
    B -- "notify 5b833c67" --> A
    subgraph Stack
      direction TB
      L1["GATT service 5b833e25 (TANDEM_SSH)"] --> L2["Tandem frame<br/>3E · type · seq · len · payload · sum · 3C"]
      L2 --> L3["SSH message<br/>4-byte type: GET_STATES / EXEC_COMMAND / NOTIFY_STATES"]
      L3 --> L4["protobuf<br/>short keys: Va = volume, Aa = power, Pa = input…"]
    end
```

### Protocol at a glance

**1. GATT.** Base UUID `5b83xxxx-6bc7-4802-8e9a-723ceca4bd8f`

| Role | UUID |
|---|---|
| Service `TANDEM_SSH` | `5b833e25-…` |
| Write (client → bar) | `5b833c66-…` (write without response) |
| Notify (bar → client) | `5b833c67-…` |
| Writable value length | `5b833c91-…` (read, u16 BE, **needs an encrypted link**) |
| Determine MTU | `5b833c93-…` (notify, `01` = determined) |

**2. Framing.**

```
3E | escape( type | seq | len:u32be | payload | sum8 ) | 3C
escape: 3C→3D 2C   3D→3D 2D   3E→3D 2E          sum8 = byte sum & 0xFF
type 0x07 DATA_SSH, 0x27 LARGE_DATA_SSH, 0x01 ACK   ·   ACK carries seq = 1 − received seq
```

**3. Messages.** The payload starts with a 4-byte message type, followed by protobuf:

```text
EXEC_COMMAND_REQUEST (00 00 02 02):  1 { 1: "Va", 2: 1, 4: { 1: 12 } }   → set volume to 12
NOTIFY_STATES_RESPONSE (00 00 01 04): 1 { 1: "Va", 2: { 1: 12 } }         ← volume is now 12
```

| Key | Type | Meaning |
|---|---|---|
| `Aa` | bool | power (power-on over BLE works from "off") |
| `Va` | int | volume (absolute) |
| `Vb` | bool | mute |
| `Pa` | enum | input: `0` TV · `1` Bluetooth · `2` Audio In |
| `Vd` | int | subwoofer level (−10 … +10) |
| `Vf` | int | rear speakers level (−10 … +10) |
| `Sa` | bool | sound field |
| `Sd` | bool | voice mode (enables voice level `Sk`, −6 … +6) |
| `Se` | bool | night mode |

The full specification, with the source of every line (APK class, capture frame or live test), is in **[`docs/PROTOCOL.md`](docs/PROTOCOL.md)** (in Portuguese).

## 🚀 Quick start

```bash
git clone https://github.com/tigercraft4/sony-bravia-theatre-ble
cd sony-bravia-theatre-ble
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# offline: codec tests against real payloads
.venv/bin/python sony_bt.py selftest

# find the bar (passive scan, sends nothing)
.venv/bin/python sony_bt.py scan
```

The bar uses a **rotating random BLE address**, so the library finds it by the stable `device_id` in its advertising data:

```bash
.venv/bin/python sony_bt.py -v handshake <device_id>   # GATT reads only, no commands
```

Library usage (the first encrypted read triggers a Just Works pairing; accept it if your OS asks):

```python
import asyncio
from sony_bt import SonyBar, INITIAL_KEYS

async def main():
    bar = SonyBar("<device_id>")
    await bar.connect()
    await bar.protocol_version()
    print(await bar.get_states(INITIAL_KEYS))   # {'Aa': True, 'Va': 10, 'Pa': 0, ...}
    await bar.set("Va", 12)                     # volume 12
    await bar.set("Vb", 1)                      # mute
    await bar.disconnect()

asyncio.run(main())
```

## 🏠 Home Assistant

`custom_components/sony_bravia_theatre` is a skeleton integration:

- **Bluetooth discovery** (Sony company ID `0x012D` + service `0xFD82`, and the "Tandem over BLE" capability bit in the advertising)
- **Persistent GATT connection** through `bleak-retry-connector`, so it works with the local adapter or an **ESPHome Bluetooth proxy**
- **Push state** from `NOTIFY_STATES` (no polling)
- **`media_player`** with power, volume (set/step), mute and source (TV / Bluetooth / Audio In)
- **`switch`** entities for sound field, voice mode and night mode
- **`number`** sliders for subwoofer and rear levels

See [`docs/HA_INTEGRATION.md`](docs/HA_INTEGRATION.md) for the architecture, an ESPHome proxy config and the limitations.

## 🔬 Capture your own traffic

You don't need to trust these notes: record the app yourself and decode it.

1. iPhone: install Apple's *Bluetooth Logging* profile and reboot. Android: enable the HCI snoop log.
2. Record with PacketLogger. The command line works too: `packetlogger convert -u <UDID> -o session.pklg`.
3. Decode:

```bash
.venv/bin/python tools/decode_capture.py session.pklg --json session.json --allowlist allow.txt
```

Step-by-step guide: [`docs/CAPTURE_IPHONE.md`](docs/CAPTURE_IPHONE.md).

## 🛡️ Safety by design

- Firmware-related messages (`GET_FW_UPDATE_CHECK_INFO`, `SEND_FW_DATA_TX`) are **always refused**.
- `SonyBar.set()` only accepts keys **observed in real traffic**, within observed ranges (volume capped at 30).
- Anything else must be on an explicit allowlist generated from a capture.

## 🧩 Open problems

- **Bonding.** The control session requires an encrypted link (`Insufficient Encryption` on `c91`). A capture of a fresh pairing shows the bar answers as **NoInputNoOutput with LE Secure Connections ("Just Works")**, with no button or PIN on the bar side. The app's "move closer" step is only a phone-side RSSI check. A second client bonds on its own: verified from a Mac (CoreBluetooth). Still to verify: bonding through Home Assistant / an ESPHome proxy, and how many bonds the bar keeps.
- Maximum volume; whether the voice level (`Sk`) is writable.
- Only tested on firmware `001.077`, protocol version 2.

Contributions, captures from other BRAVIA Theatre models and corrections are very welcome. Please **strip addresses and identifiers** from captures before sharing them.

## 🗂️ Repository layout

```
sony_bt.py                         library + CLI (framing, seq/ACK, protobuf, BLE client)
tools/decode_capture.py            .pklg / btsnoop → readable Tandem/SSH messages
tools/pb.py                        schema-less protobuf dumper
tools/scan.py, tools/diag_read.py  passive scan, read-only GATT diagnostics (also triggers pairing)
tools/poc_test.py                  end-to-end test: initial sequence, get_states, volume +1/-1
tests/exec_vectors.txt             real EXEC_COMMAND payloads used by the selftest
custom_components/                 Home Assistant integration skeleton
docs/                              protocol spec, capture guide, HA design (PT)
```

## 📜 License

[MIT](LICENSE). Reverse engineering was done for interoperability with a device I own. No DRM was circumvented and no Sony servers or accounts were involved.
