#!/usr/bin/env python3
"""
Decodifica uma captura Bluetooth (.pklg do PacketLogger ou btsnoop_hci.log do Android)
e mostra as tramas Tandem/SSH em claro.

  python tools/decode_capture.py captures/sessao1.pklg
  python tools/decode_capture.py captures/sessao1.pklg --allowlist captures/allow.txt
  python tools/decode_capture.py captures/sessao1.pklg --json captures/sessao1.json

Precisa de `tshark` no PATH. Considera:
  ATT Write Command (0x52) / Write Request (0x12)  -> app -> barra
  ATT Handle Value Notification (0x1b) / Indication (0x1d) -> barra -> app
As tramas são reconstruídas por handle; só se mostram as que têm checksum válido.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sony_bt import DataType, Deframer, MsgType, parse_ssh  # noqa: E402

TX_OPS = {0x52, 0x12}
RX_OPS = {0x1B, 0x1D}
FIELDS = ["frame.number", "frame.time", "btatt.opcode", "btatt.handle", "btatt.value", "btatt.uuid128"]


def run_tshark(path: str):
    cmd = ["tshark", "-r", path, "-Y", "btatt.value", "-T", "fields", "-E", "separator=\t",
           "-E", "occurrence=f"] + sum((["-e", f] for f in FIELDS), [])
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        cols = (line.split("\t") + [""] * len(FIELDS))[: len(FIELDS)]
        num, ts, op, handle, value, uuid = cols
        if not op or not value:
            continue
        yield int(num), ts, int(op, 0), int(handle, 0) if handle else -1, bytes.fromhex(value.replace(":", "")), uuid


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("capture")
    ap.add_argument("--allowlist", help="escreve os payloads SSH enviados pela app (msgtype+data, hex)")
    ap.add_argument("--json", help="exporta as mensagens para JSON")
    ap.add_argument("--all", action="store_true", help="mostra também ACKs")
    a = ap.parse_args()

    deframers: dict[tuple[str, int], Deframer] = defaultdict(Deframer)
    sent_payloads: list[str] = []
    rows = []
    for num, ts, op, handle, value, uuid in run_tshark(a.capture):
        if op in TX_OPS:
            d = "TX"
        elif op in RX_OPS:
            d = "RX"
        else:
            continue
        for fr in deframers[(d, handle)].feed(value):
            if fr.dtype == DataType.ACK and not a.all:
                continue
            msg = parse_ssh(fr)
            row = {"frame": num, "time": ts.strip(), "dir": d, "handle": f"0x{handle:04x}", "uuid": uuid,
                   "dtype": fr.type_name, "seq": fr.seq}
            if msg:
                row["msg"] = msg.msg_type.name if msg.msg_type else msg.raw_type.hex()
                j = msg.try_json()
                row["data"] = j if j is not None else msg.data.hex()
                if d == "TX":
                    sent_payloads.append(fr.payload.hex())
            else:
                row["payload"] = fr.payload.hex()
            rows.append(row)
            arrow = "app→barra" if d == "TX" else "barra→app"
            detail = row.get("msg", "") + " " + (json.dumps(row["data"], ensure_ascii=False) if "data" in row else row.get("payload", ""))
            print(f"#{num:<6} {row['time'][-18:]} {arrow} h={row['handle']} {fr.type_name}/seq{fr.seq} {detail}")

    if a.allowlist:
        with open(a.allowlist, "w") as f:
            for p in dict.fromkeys(sent_payloads):
                mt = MsgType.parse(bytes.fromhex(p[:8]))
                f.write(f"{p}  # {mt.name if mt else p[:8]}\n")
        print(f"\nallowlist: {len(set(sent_payloads))} payloads -> {a.allowlist}")
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
    if not rows:
        print("Nenhuma trama Tandem válida encontrada. Confirma que a captura inclui a ligação GATT da app.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
