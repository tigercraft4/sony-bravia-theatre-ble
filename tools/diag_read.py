"""Diagnóstico só-leitura: liga, lê WRITABLE_VALUE_LENGTH com timeout longo, com/sem DETERMINE_MTU antes."""
import asyncio, sys, time, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bleak import BleakScanner, BleakClient
from sony_bt import parse_adv, SONY_COMPANY_ID, CHR_WRITABLE_VALUE_LENGTH, CHR_DETERMINE_MTU

async def main(devid, mode):
    dev = await BleakScanner.find_device_by_filter(
        lambda d, a: (parse_adv(a.manufacturer_data.get(SONY_COMPANY_ID, b"")) or {}).get("device_id") == devid, timeout=20)
    print("dev", dev)
    async with BleakClient(dev, timeout=20) as c:
        print("connected mtu", c.mtu_size)
        if mode == "mtu":
            ev = asyncio.Event()
            await c.start_notify(CHR_DETERMINE_MTU, lambda _, d: (print("c93:", bytes(d).hex()), ev.set()))
            await asyncio.wait_for(ev.wait(), 3); await c.stop_notify(CHR_DETERMINE_MTU)
        t = time.monotonic()
        try:
            v = await asyncio.wait_for(c.read_gatt_char(CHR_WRITABLE_VALUE_LENGTH), 40)
            print(f"c91 = {bytes(v).hex()} ({time.monotonic()-t:.1f}s)")
        except Exception as e:
            print(f"c91 read falhou após {time.monotonic()-t:.1f}s: {type(e).__name__} {e}")
asyncio.run(main(sys.argv[1], sys.argv[2]))
