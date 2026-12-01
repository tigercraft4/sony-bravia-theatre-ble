"""Decoder protobuf genérico (sem schema) para inspecionar payloads SSH."""
from __future__ import annotations


def _varint(b: bytes, i: int):
    r = s = 0
    while True:
        if i >= len(b):
            raise ValueError("varint truncado")
        x = b[i]; i += 1
        r |= (x & 0x7F) << s; s += 7
        if not x & 0x80:
            return r, i


def decode(b: bytes, depth: int = 0):
    """Devolve lista de (campo, tipo, valor). LEN tenta sub-mensagem, depois utf-8, depois hex."""
    out, i = [], 0
    while i < len(b):
        key, i = _varint(b, i)
        f, wt = key >> 3, key & 7
        if f == 0:
            raise ValueError("campo 0")
        if wt == 0:
            v, i = _varint(b, i); out.append((f, "v", v))
        elif wt == 2:
            n, i = _varint(b, i)
            if i + n > len(b):
                raise ValueError("LEN truncado")
            chunk = b[i:i + n]; i += n
            sub = None
            if chunk and depth < 8:
                try:
                    sub = decode(chunk, depth + 1)
                except ValueError:
                    sub = None
            txt = None
            try:
                t = chunk.decode("utf-8")
                if t.isprintable():
                    txt = t
            except UnicodeDecodeError:
                pass
            if txt is not None and (sub is None or len(txt) >= 1 and all(c.isalnum() or c in "._-: /" for c in txt)):
                out.append((f, "s", txt))
            elif sub is not None:
                out.append((f, "m", sub))
            else:
                out.append((f, "b", chunk.hex()))
        elif wt == 5:
            out.append((f, "i32", int.from_bytes(b[i:i + 4], "little"))); i += 4
        elif wt == 1:
            out.append((f, "i64", int.from_bytes(b[i:i + 8], "little"))); i += 8
        else:
            raise ValueError(f"wire type {wt}")
    return out


def fmt(fields) -> str:
    parts = []
    for f, t, v in fields:
        if t == "m":
            parts.append(f"{f}{{{fmt(v)}}}")
        elif t == "s":
            parts.append(f'{f}:"{v}"')
        else:
            parts.append(f"{f}:{v}")
    return " ".join(parts)
