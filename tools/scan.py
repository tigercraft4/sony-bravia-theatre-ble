"""Scan BLE passivo: lista dispositivos Sony / com serviços 5b83xxxx. Não liga nem escreve."""
import asyncio, sys
from bleak import BleakScanner
SONY_CID = 0x012D  # Bluetooth SIG company id "Sony Corporation"
async def main(t=15.0):
    seen = await BleakScanner.discover(timeout=t, return_adv=True)
    for addr, (dev, adv) in seen.items():
        uu = [u for u in adv.service_uuids if u.lower().endswith("6bc7-4802-8e9a-723ceca4bd8f")]
        sony = SONY_CID in adv.manufacturer_data
        if uu or sony or (adv.local_name and any(k in adv.local_name.upper() for k in ("BRAVIA", "HT-", "SONY"))):
            md = {hex(k): v.hex() for k, v in adv.manufacturer_data.items()}
            print(f"{addr}  rssi={adv.rssi}  name={adv.local_name!r}  services={uu or adv.service_uuids}  mfr={md}")
asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 15.0))
