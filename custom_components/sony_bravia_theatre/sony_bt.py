#!/usr/bin/env python3
"""
sony_bt — biblioteca e CLI de prova de conceito para o protocolo "Tandem over BLE (SSH)"
da Sony BRAVIA Theatre System 6 (HT-S60).

Tudo o que está aqui vem da análise estática do APK jp.co.sony.hes.home 3.11.0
(ver PROTOCOL.md para a origem de cada constante). Ainda NÃO foi validado contra a barra.

Regras de segurança aplicadas no código:
  * mensagens de firmware (GET_FW_UPDATE_CHECK_INFO, SEND_FW_DATA_TX) são recusadas sempre;
  * EXEC_COMMAND e GET_STATES com payload arbitrário só são enviados se o payload exato
    estiver na allowlist (ficheiro gerado a partir de uma captura: tools/decode_capture.py --allowlist).

Uso rápido:
  python sony_bt.py selftest
  python sony_bt.py scan
  python sony_bt.py handshake <ADDR>           # só GATT: reads + ativar notify; não envia tramas Tandem
  python sony_bt.py listen <ADDR> [--seconds N]
  python sony_bt.py send <ADDR> <MSGTYPE> <HEX_DATA> --allowlist allow.txt
"""
from __future__ import annotations

import argparse
import asyncio
import enum
import json
import logging
import struct
import sys
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

log = logging.getLogger("sony_bt")

# ---------------------------------------------------------------------------
# GATT  (APK: H6/E.java, H6/h.java)
# ---------------------------------------------------------------------------
_BASE = "-6bc7-4802-8e9a-723ceca4bd8f"
SVC_TANDEM_SSH = "5b833e25" + _BASE            # TANDEM_SSH_SERVICE
CHR_TANDEM_TO_ACC = "5b833c66" + _BASE          # write (app -> barra)
CHR_TANDEM_FROM_ACC = "5b833c67" + _BASE        # notify (barra -> app)
CHR_WRITABLE_VALUE_LENGTH = "5b833c91" + _BASE  # read u16 BE
CHR_DETERMINE_MTU = "5b833c93" + _BASE          # notify 1 byte: 1 = MTU_IS_DETERMINED
CHR_OPTIMAL_MTU = "5b833c94" + _BASE            # read u16 BE (23..512)
ADV_SERVICE_16 = "0000fd82-0000-1000-8000-00805f9b34fb"  # visto no scan passivo
SONY_COMPANY_ID = 0x012D

DEFAULT_CHUNK = 17  # Q6/a.java: f5222N = 17

# ---------------------------------------------------------------------------
# Framing Tandem  (APK: R6/a.java, R6/b.java, R6/c.java, R6/d.java, T6/b.java)
# ---------------------------------------------------------------------------
SOF, EOF, ESC = 0x3E, 0x3C, 0x3D


class DataType(enum.IntEnum):
    DATA = 0x00
    ACK = 0x01
    LARGE_DATA_COMMON = 0x02
    DATA_SSH = 0x07
    DATA_ICD = 0x09
    DATA_EV = 0x0A
    DATA_MDR = 0x0C
    SHOT = 0x0D
    DATA_MDR_NO2 = 0x0E
    SHOT_16 = 0x10
    SHOT_MC_NO1 = 0x12
    SHOT_ICD = 0x19
    SHOT_EV = 0x1A
    SHOT_MDR = 0x1C
    SHOT_COMMON = 0x1D
    LARGE_DATA_COMMON_1E = 0x1E
    LARGE_DATA_SSH = 0x27
    LARGE_DATA_COMMON_2D = 0x2D


# tipos que exigem ACK (2.º campo do enum R6.a)
NEEDS_ACK = {0x00, 0x02, 0x07, 0x09, 0x0A, 0x0C, 0x0D, 0x0E, 0x27, 0x2D}


def checksum(data: bytes) -> int:
    """T6/b.java: soma simples dos bytes, truncada a 8 bits."""
    return sum(data) & 0xFF


def escape(data: bytes) -> bytes:
    """R6/c.java d(): 3C->3D 2C, 3D->3D 2D, 3E->3D 2E."""
    out = bytearray()
    for b in data:
        if b in (0x3C, 0x3D, 0x3E):
            out += bytes((ESC, b & 0xEF))
        else:
            out.append(b)
    return bytes(out)


def unescape(data: bytes) -> bytes:
    """R6/b.java e(): 3D x -> x | 0x10."""
    out = bytearray()
    it = iter(data)
    for b in it:
        if b == ESC:
            try:
                out.append(next(it) | 0x10)
            except StopIteration:
                raise ValueError("ESC no fim da trama")
        else:
            out.append(b)
    return bytes(out)


def encode_frame(dtype: int, seq: int, payload: bytes = b"") -> bytes:
    """R6/c.java c(): 3E | esc(type seq len32BE payload sum) | 3C."""
    body = bytes((dtype & 0xFF, seq & 0xFF)) + struct.pack(">I", len(payload)) + payload
    body += bytes((checksum(body),))
    return bytes((SOF,)) + escape(body) + bytes((EOF,))


def encode_ack(received_seq: int) -> bytes:
    """P6/c.java: o ACK leva seq = 1 - seq_recebido."""
    return encode_frame(DataType.ACK, 1 - received_seq)


@dataclass
class Frame:
    dtype: int
    seq: int
    payload: bytes

    @property
    def type_name(self) -> str:
        try:
            return DataType(self.dtype).name
        except ValueError:
            return f"0x{self.dtype:02X}"


class Deframer:
    """Junta chunks de notificação e devolve tramas completas e válidas (R6/b.java write())."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._in_frame = False

    def feed(self, chunk: bytes) -> list[Frame]:
        frames: list[Frame] = []
        for b in chunk:
            if not self._in_frame:
                if b == SOF:
                    self._in_frame = True
                    self._buf.clear()
                continue
            if b == EOF:
                self._in_frame = False
                f = self._parse(bytes(self._buf))
                if f:
                    frames.append(f)
                continue
            self._buf.append(b)
        return frames

    @staticmethod
    def _parse(raw: bytes) -> Optional[Frame]:
        try:
            body = unescape(raw)
        except ValueError as e:
            log.warning("unescape falhou: %s", e)
            return None
        if len(body) < 7:
            log.warning("trama curta: %s", body.hex(" "))
            return None
        if checksum(body[:-1]) != body[-1]:
            log.warning("checksum errado: %s", body.hex(" "))
            return None
        (length,) = struct.unpack(">I", body[2:6])
        payload = body[6:-1]
        if length != len(payload):
            log.warning("len no header=%d, real=%d", length, len(payload))
            payload = payload[:length]
        return Frame(body[0], body[1], payload)


# ---------------------------------------------------------------------------
# Mensagens SSH  (APK: S6/c.java, U6/b.java)
# ---------------------------------------------------------------------------
class MsgType(enum.Enum):
    GET_STATES_REQUEST = bytes((0, 0, 0x01, 0x00))
    GET_STATES_RESPONSE = bytes((0, 0, 0x01, 0x01))
    NOTIFY_STATES_RESPONSE = bytes((0, 0, 0x01, 0x04))
    GET_CAPABILITIES_REQUEST = bytes((0, 0, 0x01, 0x10))
    GET_CAPABILITIES_RESPONSE = bytes((0, 0, 0x01, 0x11))
    EXEC_COMMAND_REQUEST = bytes((0, 0, 0x02, 0x02))
    EXEC_COMMAND_RESPONSE = bytes((0, 0, 0x02, 0x03))
    GET_PROTOCOL_VERSION_INFO_REQUEST = bytes((0, 0, 0x10, 0x00))
    GET_PROTOCOL_VERSION_INFO_RESPONSE = bytes((0, 0, 0x10, 0x01))
    GET_MODEL_INFO_REQUEST = bytes((0, 0, 0x10, 0x10))
    GET_MODEL_INFO_RESPONSE = bytes((0, 0, 0x10, 0x11))
    GET_VERSION_AND_ID_INFO_REQUEST = bytes((0, 0, 0x10, 0x20))
    GET_VERSION_AND_ID_INFO_RESPONSE = bytes((0, 0, 0x10, 0x21))
    GET_ATTRIBUTES_REQUEST = bytes((0, 0, 0x10, 0x30))
    GET_ATTRIBUTES_RESPONSE = bytes((0, 0, 0x10, 0x31))
    GET_FW_UPDATE_CHECK_INFO_REQUEST = bytes((0, 0, 0x10, 0x40))
    GET_FW_UPDATE_CHECK_INFO_RESPONSE = bytes((0, 0, 0x10, 0x41))
    SEND_FW_DATA_TX = bytes((0, 0, 0x11, 0x07))

    @classmethod
    def parse(cls, b: bytes) -> Optional["MsgType"]:
        for m in cls:
            if m.value == b:
                return m
        return None


FORBIDDEN = {MsgType.GET_FW_UPDATE_CHECK_INFO_REQUEST, MsgType.SEND_FW_DATA_TX}
# pedidos só de leitura e sem payload (sequência inicial da app: _tandemInitialSequence)
READ_ONLY_NO_PAYLOAD = {
    MsgType.GET_PROTOCOL_VERSION_INFO_REQUEST,
    MsgType.GET_MODEL_INFO_REQUEST,
    MsgType.GET_VERSION_AND_ID_INFO_REQUEST,
}


@dataclass
class SshMessage:
    msg_type: Optional[MsgType]
    raw_type: bytes
    data: bytes
    seq: int
    dtype: int

    def try_json(self):
        try:
            return json.loads(self.data.decode("utf-8"))
        except Exception:
            return None

    def __str__(self) -> str:
        name = self.msg_type.name if self.msg_type else self.raw_type.hex()
        j = self.try_json()
        body = json.dumps(j, ensure_ascii=False) if j is not None else self.data.hex(" ")
        return f"[{name}] {body}"


def parse_ssh(frame: Frame) -> Optional[SshMessage]:
    if frame.dtype not in (DataType.DATA_SSH, DataType.LARGE_DATA_SSH) or len(frame.payload) < 4:
        return None
    rt = frame.payload[:4]
    return SshMessage(MsgType.parse(rt), rt, frame.payload[4:], frame.seq, frame.dtype)


class Allowlist:
    """Payloads (msgtype+data, em hex) autorizados a ser enviados. Gerado da captura."""

    def __init__(self, entries: set[str]):
        self.entries = entries

    @classmethod
    def load(cls, path: Optional[str]) -> "Allowlist":
        if not path:
            return cls(set())
        with open(path) as f:
            return cls({ln.split("#")[0].strip().lower().replace(" ", "") for ln in f if ln.split("#")[0].strip()})

    def allows(self, payload: bytes) -> bool:
        return payload.hex() in self.entries


# ---------------------------------------------------------------------------
# Camada de aplicação: protobuf  (CAPTURA captures/sessao1.pklg — ver PROTOCOL.md §7)
# ---------------------------------------------------------------------------
# tipo -> (campo no pedido EXEC, campo na resposta/notificação)
VALUE_FIELDS = {"int": (4, 2), "bool": (5, 3), "enum": (8, 6)}
RESP_TYPES = {2: "int", 3: "bool", 5: "str", 6: "enum", 8: "bytes"}

# Chaves observadas na captura, com significado deduzido do comportamento.
# (tipo, mínimo, máximo) — o cliente só aceita valores dentro destes limites.
KEYS = {
    "Aa": ("bool", 0, 1),     # power (CAPTURA: Aa=0 desliga, Aa=1 liga; funciona a partir do "off")
    "Va": ("int", 0, 30),     # volume absoluto (CAPTURA: 10..13; limite 30 por segurança de audição)
    "Vb": ("bool", 0, 1),     # mute
    "Pa": ("enum", 0, 2),     # entrada: 0 = TV, 1 = Bluetooth, 2 = Audio In (opções em PaB)
    "Sa": ("bool", 0, 1),     # sound field on/off (CAPTURA sessão 2: 6 toques)
    "Sd": ("bool", 0, 1),     # voice mode (CAPTURA sessão 2: 4 toques; ativa Sk = nível da voz)
    "Se": ("bool", 0, 1),     # night mode (CAPTURA sessão 2: 2 toques)
    "Vd": ("int", -10, 10),   # nível do subwoofer (CAPTURA: -10..10)
    "Vf": ("int", -10, 10),   # nível das traseiras (CAPTURA sessão 2: -10..10)
    "Ae": ("bool", 1, 1),     # enviado pela app logo após o GET_STATES inicial (registo de notificações?)
}


def _pb_varint(n: int) -> bytes:
    if n < 0:
        n += 1 << 64            # int64 negativo: complemento para 2 em 10 bytes (visto na captura)
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _pb_len(field: int, data: bytes) -> bytes:
    return _pb_varint(field << 3 | 2) + _pb_varint(len(data)) + data


def _pb_vint(field: int, n: int) -> bytes:
    return _pb_varint(field << 3) + _pb_varint(n)


def build_exec(key: str, value: int) -> bytes:
    """EXEC_COMMAND_REQUEST data: 1{1:key 2:1 <campo>{1:value}}."""
    if key not in KEYS:
        raise PermissionError(f"chave {key!r} não foi observada na captura")
    kind, lo, hi = KEYS[key]
    if not lo <= int(value) <= hi:
        raise ValueError(f"{key}={value} fora de [{lo},{hi}]")
    req_field = VALUE_FIELDS[kind][0]
    inner = _pb_vint(1, int(value))  # a app envia sempre o valor, mesmo 0 (CAPTURA: ...2a020800)
    cmd = _pb_len(1, key.encode()) + _pb_vint(2, 1) + _pb_len(req_field, inner)
    return _pb_len(1, cmd)


def build_get_states(keys: list[str]) -> bytes:
    return b"".join(_pb_len(1, k.encode()) for k in keys)


def _pb_iter(b: bytes):
    i = 0
    while i < len(b):
        key = 0; s = 0
        while True:
            x = b[i]; i += 1; key |= (x & 0x7F) << s; s += 7
            if not x & 0x80:
                break
        f, wt = key >> 3, key & 7
        if wt == 0:
            v = 0; s = 0
            while True:
                x = b[i]; i += 1; v |= (x & 0x7F) << s; s += 7
                if not x & 0x80:
                    break
            yield f, v
        elif wt == 2:
            n = 0; s = 0
            while True:
                x = b[i]; i += 1; n |= (x & 0x7F) << s; s += 7
                if not x & 0x80:
                    break
            yield f, b[i:i + n]; i += n
        else:
            raise ValueError(f"wire type {wt} inesperado")


def parse_states(data: bytes) -> dict:
    """GET_STATES_RESPONSE / NOTIFY_STATES_RESPONSE -> {chave: valor}."""
    out = {}
    for f, st in _pb_iter(data):
        if f != 1 or not isinstance(st, bytes):
            continue
        key, val = None, None
        for g, v in _pb_iter(st):
            if g == 1:
                key = v.decode("utf-8", "replace")
            elif g in RESP_TYPES:
                kind = RESP_TYPES[g]
                inner = dict(_pb_iter(v)).get(1, 0 if kind != "str" else "") if v else (0 if kind != "str" else "")
                if kind == "int" and isinstance(inner, int) and inner >= 1 << 63:
                    inner -= 1 << 64
                elif kind == "bool":
                    inner = bool(inner)
                elif kind == "str" and isinstance(inner, bytes):
                    inner = inner.decode("utf-8", "replace")
                elif kind == "bytes" and isinstance(inner, bytes):
                    inner = list(inner)
                val = inner
        if key is not None:
            out[key] = val
    return out


# GET_STATES inicial da app (CAPTURA frame #778): chaves pedidas
INITIAL_KEYS = ["Aa", "Va", "Vb", "Pa", "PaB", "Sa", "SaA", "Sd", "SdA", "Se", "SeA",
                "Vd", "VdA", "Vf", "VfA", "Sk", "Ska", "Skb", "Pj", "Pl", "Po", "Yl"]


# ---------------------------------------------------------------------------
# Cliente BLE
# ---------------------------------------------------------------------------
class SonyBar:
    def __init__(self, address: str, allowlist: Optional[Allowlist] = None,
                 ack_timeout: float = 2.0, retries: int = 3) -> None:
        self.address = address
        self.allowlist = allowlist or Allowlist(set())
        self.ack_timeout = ack_timeout     # valores reais da app ainda não extraídos
        self.retries = retries
        self._client = None
        self._deframer = Deframer()
        self._seq = 0                      # P6/c.java f4997b começa em 0
        self._last_rx_seq: Optional[int] = None
        self._ack_event = asyncio.Event()
        self._ack_seq: Optional[int] = None
        self._send_lock = asyncio.Lock()
        self._mtu_determined = asyncio.Event()
        self.chunk = DEFAULT_CHUNK
        self.optimal_mtu: Optional[int] = None
        self.messages: asyncio.Queue[SshMessage] = asyncio.Queue()
        self.on_message: Optional[Callable[[SshMessage], Awaitable[None] | None]] = None
        self.timings: dict[str, float] = {}

    # ---- ligação / handshake (Q6/a.java e.call()) ----
    async def connect(self, timeout: float = 20.0, disconnected_callback=None) -> None:
        """`self.address` pode ser string (MAC/UUID macOS) ou um bleak BLEDevice (HA)."""
        t0 = time.monotonic()
        try:
            from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
            if isinstance(self.address, str):
                from bleak import BleakScanner
                if len(self.address) == 8:  # device-id do advertising (estável; o endereço roda — RPA)
                    want = self.address.lower()
                    dev = await BleakScanner.find_device_by_filter(
                        lambda d, adv: (parse_adv(adv.manufacturer_data.get(SONY_COMPANY_ID, b"")) or {})
                        .get("device_id") == want, timeout=timeout)
                else:
                    dev = await BleakScanner.find_device_by_address(self.address, timeout=timeout)
                if dev is None:
                    raise RuntimeError(f"{self.address} não encontrado no scan")
            else:
                dev = self.address
            self._client = await establish_connection(
                BleakClientWithServiceCache, dev, "sony_bt", disconnected_callback=disconnected_callback)
        except ImportError:
            from bleak import BleakClient
            self._client = BleakClient(self.address, timeout=timeout, disconnected_callback=disconnected_callback)
            await self._client.connect()
        self.timings["connect"] = time.monotonic() - t0
        svc = self._client.services.get_service(SVC_TANDEM_SSH)
        if svc is None:
            raise RuntimeError("serviço TANDEM_SSH 5b833e25 não encontrado")
        chars = {c.uuid.lower(): c for c in svc.characteristics}
        log.info("características em e25: %s", {u[:8]: c.properties for u, c in chars.items()})

        t1 = time.monotonic()
        if CHR_OPTIMAL_MTU in chars:
            v = await self._client.read_gatt_char(CHR_OPTIMAL_MTU)
            self.optimal_mtu = struct.unpack(">H", bytes(v[:2]))[0]
            log.info("OPTIMAL_MTU = %d (MTU negociado pelo SO = %s)", self.optimal_mtu,
                     getattr(self._client, "mtu_size", "?"))
            # bleak não permite pedir MTU em todos os backends; o SO negoceia sozinho.

        if CHR_DETERMINE_MTU in chars:
            await self._client.start_notify(CHR_DETERMINE_MTU, self._on_determine_mtu)
            try:
                await asyncio.wait_for(self._mtu_determined.wait(), 3.0)
            except asyncio.TimeoutError:
                log.warning("DETERMINE_MTU sem notificação 0x01 em 3 s (a app aborta aqui)")
            await self._client.stop_notify(CHR_DETERMINE_MTU)

        v = await self._read_encrypted(CHR_WRITABLE_VALUE_LENGTH)
        self.chunk = struct.unpack(">H", bytes(v[:2]))[0] or DEFAULT_CHUNK
        log.info("WRITABLE_VALUE_LENGTH = %d", self.chunk)

        await self._client.start_notify(CHR_TANDEM_FROM_ACC, self._on_tandem_notify)
        self.timings["handshake"] = time.monotonic() - t1

    async def _read_encrypted(self, uuid: str) -> bytearray:
        """Lê uma característica que exige link encriptado (c91).

        BlueZ e CoreBluetooth costumam elevar a segurança sozinhos ao receber
        `Insufficient Encryption`. O proxy ESPHome não: devolve o erro. Nesse caso
        pede-se o emparelhamento (LE Secure Connections Just Works, ver PROTOCOL.md §8)
        e repete-se a leitura.
        """
        try:
            return await self._client.read_gatt_char(uuid)
        except Exception as err:  # noqa: BLE001 — o tipo depende do backend (BlueZ/ESPHome/macOS)
            log.info("leitura encriptada falhou (%s); a pedir emparelhamento", err)
        t = time.monotonic()
        paired = await self._client.pair()
        self.timings["pair"] = time.monotonic() - t
        log.info("pair() -> %s em %.1f s", paired, self.timings["pair"])
        return await self._client.read_gatt_char(uuid)

    async def disconnect(self) -> None:
        if self._client:
            await self._client.disconnect()

    def _on_determine_mtu(self, _c, data: bytearray) -> None:
        log.debug("DETERMINE_MTU notify: %s", bytes(data).hex())
        if bytes(data[:1]) == b"\x01":
            self._mtu_determined.set()

    # ---- receção ----
    def _on_tandem_notify(self, _c, data: bytearray) -> None:
        log.debug("RX chunk %s", bytes(data).hex(" "))
        for fr in self._deframer.feed(bytes(data)):
            asyncio.get_running_loop().create_task(self._handle_frame(fr))

    async def _handle_frame(self, fr: Frame) -> None:
        log.debug("RX frame %s seq=%d %s", fr.type_name, fr.seq, fr.payload.hex(" "))
        if fr.dtype == DataType.ACK:
            # P6/c.java a.b(): ACK válido tem seq diferente do nosso seq atual
            if fr.seq != self._seq:
                self._ack_seq = fr.seq
                self._ack_event.set()
            else:
                log.warning("ACK inválido (seq=%d igual ao atual) — ignorado", fr.seq)
            return
        if fr.dtype in NEEDS_ACK:
            await self._write_raw(encode_ack(fr.seq))
        if self._last_rx_seq == fr.seq:
            log.info("trama duplicada seq=%d descartada", fr.seq)
            return
        self._last_rx_seq = fr.seq
        msg = parse_ssh(fr)
        if msg is None:
            log.info("trama não-SSH: %s", fr)
            return
        # Numa ligação longa (HA) as NOTIFY_STATES chegam sem fim; se houver callback,
        # não se acumulam na fila (que só serve para respostas a pedidos).
        if self.on_message is None or msg.msg_type != MsgType.NOTIFY_STATES_RESPONSE:
            await self.messages.put(msg)
        if self.on_message:
            r = self.on_message(msg)
            if asyncio.iscoroutine(r):
                await r

    # ---- envio ----
    async def _write_raw(self, frame: bytes) -> None:
        for i in range(0, len(frame), self.chunk):
            part = frame[i:i + self.chunk]
            log.debug("TX chunk %s", part.hex(" "))
            await self._client.write_gatt_char(CHR_TANDEM_TO_ACC, part, response=False)

    async def _send_frame(self, dtype: int, payload: bytes) -> None:
        async with self._send_lock:
            frame = encode_frame(dtype, self._seq, payload)
            for attempt in range(self.retries + 1):
                self._ack_event.clear()
                await self._write_raw(frame)
                try:
                    await asyncio.wait_for(self._ack_event.wait(), self.ack_timeout)
                    self._seq = self._ack_seq  # P6/c.java: f4997b = seq do ACK
                    return
                except asyncio.TimeoutError:
                    log.warning("sem ACK (tentativa %d)", attempt + 1)
            raise TimeoutError("barra não respondeu com ACK")

    async def set(self, key: str, value: int) -> SshMessage:
        """EXEC_COMMAND validado contra KEYS (só chaves/intervalos observados na captura)."""
        data = build_exec(key, value)
        await self.send_ssh(MsgType.EXEC_COMMAND_REQUEST, data, _validated=True)
        return await self._wait(MsgType.EXEC_COMMAND_RESPONSE, 5.0)

    async def get_states(self, keys: list[str]) -> dict:
        await self.send_ssh(MsgType.GET_STATES_REQUEST, build_get_states(keys), _validated=True)
        return parse_states((await self._wait(MsgType.GET_STATES_RESPONSE, 5.0)).data)

    async def _wait(self, expect: MsgType, timeout: float) -> SshMessage:
        end = time.monotonic() + timeout
        while True:
            m = await asyncio.wait_for(self.messages.get(), max(0.01, end - time.monotonic()))
            if m.msg_type == expect:
                return m

    async def send_ssh(self, msg_type: MsgType, data: bytes = b"", *, large: bool = False,
                       _validated: bool = False) -> None:
        if msg_type in FORBIDDEN:
            raise PermissionError(f"{msg_type.name} está proibido (firmware)")
        payload = msg_type.value + data
        if not _validated and not (msg_type in READ_ONLY_NO_PAYLOAD and not data) and not self.allowlist.allows(payload):
            raise PermissionError(
                f"payload {payload.hex()} não está na allowlist (só se enviam payloads vistos na captura)")
        await self._send_frame(DataType.LARGE_DATA_SSH if large else DataType.DATA_SSH, payload)

    async def request(self, msg_type: MsgType, expect: MsgType, data: bytes = b"",
                      timeout: float = 5.0) -> SshMessage:
        await self.send_ssh(msg_type, data)
        end = time.monotonic() + timeout
        while True:
            m = await asyncio.wait_for(self.messages.get(), max(0.01, end - time.monotonic()))
            if m.msg_type == expect:
                return m
            log.info("mensagem não pedida: %s", m)

    # ---- atalhos (só leitura, sequência inicial da app) ----
    async def protocol_version(self) -> SshMessage:
        return await self.request(MsgType.GET_PROTOCOL_VERSION_INFO_REQUEST,
                                  MsgType.GET_PROTOCOL_VERSION_INFO_RESPONSE)

    async def model_info(self) -> SshMessage:
        return await self.request(MsgType.GET_MODEL_INFO_REQUEST, MsgType.GET_MODEL_INFO_RESPONSE)

    async def version_and_id(self) -> SshMessage:
        return await self.request(MsgType.GET_VERSION_AND_ID_INFO_REQUEST,
                                  MsgType.GET_VERSION_AND_ID_INFO_RESPONSE)


# ---------------------------------------------------------------------------
# Advertising  (APK: Z6/C2882f.java)
# ---------------------------------------------------------------------------
def parse_adv(mfr: bytes) -> Optional[dict]:
    """Manufacturer data Sony (0x012D) -> dict.

    O macOS junta ADV + SCAN_RSP num só bloco (`04 00 02 03 · … · b0 …`). Através do
    Home Assistant / proxy ESPHome os dois pacotes chegam separados, e com endereços
    (RPA) diferentes: o cabeçalho `04 00 02 03 44… 43…` num, e o bloco basic info
    (`b0 29 00 00 cb <device-id> …`) sozinho noutro, junto com o nome `LE_BRAVIA The…`.
    Os dois formatos são aceites.
    """
    if len(mfr) == 12 and mfr[0] == 0xB0:      # bloco basic info isolado (scan response)
        mfr = b"\x04\x00\x02\x01" + mfr
    if len(mfr) < 4 or mfr[:3] != b"\x04\x00\x02":
        return None
    n, i, blocks = mfr[3], 4, []
    out: dict = {"blocks": blocks}
    for _ in range(n):
        if i >= len(mfr):
            break
        hdr = mfr[i]
        ln = hdr >> 4
        body = mfr[i + 1:i + 1 + ln]
        blocks.append({"hdr": f"0x{hdr:02x}", "body": body.hex()})
        if ln == 11:  # BASIC_INFORMATION
            out.update(model_id=f"0x{body[0]:02x}", device_id=body[4:8].hex(),
                       cap0=body[8], cap1=body[9], cap2=body[10],
                       tandem_ssh_over_ble=bool(body[10] & 0x02))
        i += ln + 1
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def selftest() -> int:
    ok = True
    # vetores do próprio APK: R6/c.java f5692d / f5693e
    v = {
        "ack seq0": (encode_frame(DataType.ACK, 0), bytes([62, 1, 0, 0, 0, 0, 0, 1, 60])),
        "ack seq1": (encode_frame(DataType.ACK, 1), bytes([62, 1, 1, 0, 0, 0, 0, 2, 60])),
    }
    for name, (got, exp) in v.items():
        r = got == exp
        ok &= r
        print(f"{'OK ' if r else 'ERR'} {name}: {got.hex(' ')}")
    # round-trip com bytes que exigem escape
    p = MsgType.GET_STATES_REQUEST.value + bytes([0x3C, 0x3D, 0x3E, 0x00, 0xFF])
    fr = encode_frame(DataType.DATA_SSH, 1, p)
    d = Deframer()
    got = d.feed(fr[:5]) + d.feed(fr[5:])
    r = len(got) == 1 and got[0].payload == p and got[0].seq == 1 and got[0].dtype == 7
    ok &= r
    print(f"{'OK ' if r else 'ERR'} escape round-trip: {fr.hex(' ')}")
    # build_exec tem de reproduzir os payloads reais da captura (allowlist sem o MessageType)
    import os
    allow = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "exec_vectors.txt")
    if os.path.exists(allow):
        seen = {ln.split("#")[0].strip() for ln in open(allow) if ln.startswith("00000202")}
        probes = [("Va", 11), ("Va", 10), ("Vb", 1), ("Vb", 0), ("Pa", 0), ("Pa", 1), ("Pa", 2),
                  ("Vd", 0), ("Vd", -1), ("Vd", -10), ("Vd", 10), ("Aa", 0), ("Aa", 1), ("Ae", 1),
                  ("Sa", 0), ("Sd", 1), ("Se", 1)]
        for k, v in probes:
            got = (MsgType.EXEC_COMMAND_REQUEST.value + build_exec(k, v)).hex()
            r = got in seen
            ok &= r
            print(f"{'OK ' if r else 'ERR'} build_exec({k},{v}) = {got}")
    adv = parse_adv(bytes.fromhex("0400020344027f00014301010000b0290000cb12345678000003"))
    r = bool(adv and adv["tandem_ssh_over_ble"])
    ok &= r
    print(f"{'OK ' if r else 'ERR'} advertising scan passivo: {adv}")
    # via HA/proxy ESPHome: o bloco basic info chega sozinho (scan response, outro endereço)
    adv = parse_adv(bytes.fromhex("b0290000cb12345678000003"))
    r = bool(adv and adv["device_id"] == "12345678" and adv["tandem_ssh_over_ble"])
    ok &= r
    print(f"{'OK ' if r else 'ERR'} advertising separado (HA/ESPHome): {adv}")
    r = parse_adv(bytes.fromhex("0400020344037f00014301010000")).get("device_id") is None
    ok &= r
    print(f"{'OK ' if r else 'ERR'} cabeçalho sem basic info não tem device_id")
    return 0 if ok else 1


async def cmd_scan(t: float) -> None:
    from bleak import BleakScanner
    seen = await BleakScanner.discover(timeout=t, return_adv=True)
    for addr, (_d, adv) in seen.items():
        if SONY_COMPANY_ID in adv.manufacturer_data or ADV_SERVICE_16 in adv.service_uuids:
            info = parse_adv(adv.manufacturer_data.get(SONY_COMPANY_ID, b""))
            print(f"{addr} rssi={adv.rssi} name={adv.local_name!r} {info}")


async def cmd_session(args) -> None:
    bar = SonyBar(args.address, Allowlist.load(getattr(args, "allowlist", None)))
    bar.on_message = lambda m: print(f"{time.strftime('%H:%M:%S')} RX {m}")
    await bar.connect()
    print(f"ligado: connect={bar.timings['connect']:.2f}s handshake={bar.timings['handshake']:.2f}s "
          f"chunk={bar.chunk} optimal_mtu={bar.optimal_mtu}")
    try:
        if args.cmd == "handshake":
            return
        if args.cmd == "info":
            for f in (bar.protocol_version, bar.model_info, bar.version_and_id):
                print(await f())
        elif args.cmd == "send":
            await bar.send_ssh(MsgType[args.msgtype], bytes.fromhex(args.data))
        await asyncio.sleep(args.seconds)
    finally:
        await bar.disconnect()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-v", "--verbose", action="count", default=0)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("selftest")
    s = sp.add_parser("scan"); s.add_argument("--seconds", type=float, default=10)
    for name in ("handshake", "listen", "info"):
        p = sp.add_parser(name); p.add_argument("address"); p.add_argument("--seconds", type=float, default=0 if name != "listen" else 60)
    p = sp.add_parser("send")
    p.add_argument("address"); p.add_argument("msgtype", choices=[m.name for m in MsgType])
    p.add_argument("data", help="hex dos bytes depois do MessageType"); p.add_argument("--allowlist", required=True)
    p.add_argument("--seconds", type=float, default=5)
    a = ap.parse_args()
    logging.basicConfig(level=[logging.WARNING, logging.INFO, logging.DEBUG][min(a.verbose, 2)],
                        format="%(asctime)s %(levelname)s %(message)s")
    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "scan":
        asyncio.run(cmd_scan(a.seconds)); return 0
    asyncio.run(cmd_session(a)); return 0


if __name__ == "__main__":
    sys.exit(main())
