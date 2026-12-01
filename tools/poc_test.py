"""Teste PoC: sequência inicial observada na captura. Modo 'read' = só leituras; 'vol' = Va +1 e repõe."""
import asyncio, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sony_bt import SonyBar, INITIAL_KEYS, MsgType, parse_states

async def main(devid, mode):
    bar = SonyBar(devid)
    notes = []
    bar.on_message = lambda m: notes.append(parse_states(m.data)) if m.msg_type == MsgType.NOTIFY_STATES_RESPONSE else None
    t0 = time.monotonic()
    await bar.connect()
    print(f"connect={bar.timings['connect']:.2f}s handshake={bar.timings['handshake']:.2f}s chunk={bar.chunk}")
    try:
        print("protocol_version:", await bar.protocol_version())
        print("version_and_id :", await bar.version_and_id())
        t = time.monotonic(); st = await bar.get_states(INITIAL_KEYS)
        print(f"get_states ({time.monotonic()-t:.2f}s):", st)
        if mode == "vol":
            v = st["Va"]
            for target in (v + 1, v):
                t = time.monotonic(); r = await bar.set("Va", target)
                await asyncio.sleep(1.5)
                print(f"set Va={target}: resp={r.data.hex()} ({time.monotonic()-t:.2f}s) notifs={notes[-2:]}")
        await asyncio.sleep(2)
        print("notificações recebidas:", notes)
    finally:
        await bar.disconnect()
    print(f"total {time.monotonic()-t0:.1f}s")
asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "read"))
