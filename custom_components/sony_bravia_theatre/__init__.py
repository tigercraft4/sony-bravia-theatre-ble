"""Sony BRAVIA Theatre (BLE). O protocolo está em sony_bt.py (ver docs/PROTOCOL.md)."""
from __future__ import annotations

import asyncio
import logging
import time

from bleak.backends.device import BLEDevice

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo

from .const import CONF_DEVICE_ID, DOMAIN, RECONNECT_BACKOFF
from .sony_bt import (INITIAL_KEYS, SONY_COMPANY_ID, MsgType, SonyBar, SshMessage, _pb_iter,
                      parse_adv, parse_states)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SWITCH, Platform.NUMBER]


def device_id_of(info: bluetooth.BluetoothServiceInfoBleak) -> str | None:
    """Device-id estável do manufacturer data Sony (o endereço BLE roda: RPA)."""
    adv = parse_adv(info.manufacturer_data.get(SONY_COMPANY_ID, b""))
    return adv.get("device_id") if adv else None


def firmware_of(data: bytes) -> str | None:
    """GET_VERSION_AND_ID_INFO_RESPONSE: 1{1:"001.077" ...} -> "001.077"."""
    try:
        for f, v in _pb_iter(data):
            if f == 1 and isinstance(v, bytes):
                inner = dict(_pb_iter(v)).get(1)
                return inner.decode() if isinstance(inner, bytes) else None
    except Exception:  # noqa: BLE001
        return None
    return None


class BarConnection:
    """Ligação GATT persistente + estado alimentado por NOTIFY_STATES (push, sem polling)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.device_id: str = entry.data[CONF_DEVICE_ID]
        self.bar: SonyBar | None = None
        self.state: dict = {}
        self.available = False
        self.info: dict = {}
        self._address: str | None = None
        self._listeners: list[CALLBACK_TYPE] = []
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._closing = False
        self._disconnected = asyncio.Event()

    # ---- listeners das entidades ----
    def add_listener(self, cb: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.device_id)},
            manufacturer="Sony",
            model="BRAVIA Theatre System 6",
            name=self.entry.title,
            sw_version=self.info.get("firmware"),
        )

    # ---- descoberta ----
    @callback
    def _find_device(self) -> BLEDevice | None:
        """Anúncio com o nosso device-id; senão, o último endereço que funcionou."""
        best = None
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            if device_id_of(info) == self.device_id and (best is None or info.rssi > best.rssi):
                best = info
        if best is not None:
            self._address = best.address
            return best.device
        if self._address:
            return bluetooth.async_ble_device_from_address(self.hass, self._address, connectable=True)
        return None

    # ---- ciclo de vida ----
    async def connect(self) -> None:
        async with self._lock:
            if self.bar and self.available:
                return
            dev = self._find_device()
            if dev is None:
                raise HomeAssistantError(f"barra {self.device_id} fora do alcance de um adaptador/proxy")
            t0 = time.monotonic()
            bar = SonyBar(dev)
            bar.on_message = self._on_message
            self._disconnected.clear()
            try:
                await bar.connect(disconnected_callback=self._on_disconnect)
                # sequência inicial observada na captura (PROTOCOL.md §7.1)
                await bar.protocol_version()
                ver = await bar.version_and_id()
                states = await bar.get_states(INITIAL_KEYS)
                await bar.set("Ae", 1)
            except BaseException:
                try:
                    await bar.disconnect()
                except Exception:  # noqa: BLE001
                    pass
                raise
            if fw := firmware_of(ver.data):
                self.info["firmware"] = fw
            self.info["timings"] = {k: round(v, 2) for k, v in bar.timings.items()}
            self.info["timings"]["total"] = round(time.monotonic() - t0, 2)
            self.info["address"] = dev.address
            self.state.update(states)
            self.bar, self.available = bar, True
            _LOGGER.info("ligado à barra via %s: %s", getattr(dev, "details", {}) and dev.address,
                         self.info["timings"])
            self._notify()

    def start(self) -> None:
        self._task = self.entry.async_create_background_task(
            self.hass, self._run(), f"{DOMAIN}_{self.device_id}")

    async def _run(self) -> None:
        """Mantém a ligação: reconecta com backoff e repete a sequência inicial."""
        attempt = 0
        while not self._closing:
            if not (self.bar and self.available):
                try:
                    await self.connect()
                    attempt = 0
                except asyncio.CancelledError:
                    raise
                except Exception as err:  # noqa: BLE001
                    delay = RECONNECT_BACKOFF[min(attempt, len(RECONNECT_BACKOFF) - 1)]
                    attempt += 1
                    log = _LOGGER.warning if attempt in (1, 5) else _LOGGER.debug
                    log("ligação à barra falhou (%s: %s); nova tentativa em %ss",
                        type(err).__name__, err, delay)
                    await asyncio.sleep(delay)
                    continue
            await self._disconnected.wait()

    def _on_disconnect(self, _client) -> None:
        self.hass.loop.call_soon_threadsafe(self._handle_disconnect)

    @callback
    def _handle_disconnect(self) -> None:
        if self.available:
            _LOGGER.info("barra desligou-se do HA; a reconectar")
        self.available = False
        self.bar = None
        self._disconnected.set()
        self._notify()

    @callback
    def _on_message(self, msg: SshMessage) -> None:
        if msg.msg_type == MsgType.NOTIFY_STATES_RESPONSE:
            self.state.update(parse_states(msg.data))
            self._notify()

    async def async_set(self, key: str, value: int) -> None:
        bar = self.bar
        if bar is None or not self.available:
            raise HomeAssistantError("a barra não está ligada ao Home Assistant")
        try:
            await bar.set(key, value)
        except (TimeoutError, asyncio.TimeoutError) as err:
            raise HomeAssistantError(f"a barra não respondeu a {key}={value}") from err

    async def close(self) -> None:
        self._closing = True
        self._disconnected.set()
        if self._task:
            self._task.cancel()
        if self.bar:
            try:
                await self.bar.disconnect()
            except Exception:  # noqa: BLE001
                pass


type SonyConfigEntry = ConfigEntry[BarConnection]


async def async_setup_entry(hass: HomeAssistant, entry: SonyConfigEntry) -> bool:
    conn = BarConnection(hass, entry)
    entry.runtime_data = conn
    # As entidades começam indisponíveis e passam a disponíveis quando a ligação abre;
    # o arranque do HA não fica à espera do BLE e não há ConfigEntryNotReady fora do setup.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    conn.start()

    async def _stop(_event: Event) -> None:
        await conn.close()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SonyConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.close()
    return ok
