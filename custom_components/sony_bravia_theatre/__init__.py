"""Sony BRAVIA Theatre (BLE) — esqueleto. O protocolo está em sony_bt.py (ver PROTOCOL.md)."""
from __future__ import annotations

import asyncio
import logging

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .sony_bt import INITIAL_KEYS, MsgType, SonyBar, SshMessage, parse_states

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SWITCH, Platform.NUMBER]


class BarConnection:
    """Mantém uma ligação GATT persistente e um dicionário de estado alimentado por NOTIFY_STATES."""

    def __init__(self, hass: HomeAssistant, address: str) -> None:
        self.hass = hass
        self.address = address
        self.bar: SonyBar | None = None
        self.state: dict = {}
        self.available = False
        self._listeners: list = []
        self._lock = asyncio.Lock()

    def add_listener(self, cb):
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def ensure_connected(self) -> SonyBar:
        async with self._lock:
            if self.bar and self.available:
                return self.bar
            dev = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
            if dev is None:
                raise ConfigEntryNotReady(f"{self.address} fora de alcance de um adaptador/proxy conectável")
            bar = SonyBar(dev)
            bar.on_message = self._on_message
            await bar.connect(disconnected_callback=self._on_disconnect)
            # sequência inicial observada na captura (PROTOCOL.md §7.1)
            await bar.protocol_version()
            await bar.version_and_id()
            self.state.update(await bar.get_states(INITIAL_KEYS))
            await bar.set("Ae", 1)
            self.bar, self.available = bar, True
            self._notify()
            return bar

    def _on_disconnect(self, _client) -> None:
        _LOGGER.info("barra desligou-se")
        self.available = False
        self.hass.loop.call_soon_threadsafe(self._notify)

    def _on_message(self, msg: SshMessage) -> None:
        if msg.msg_type == MsgType.NOTIFY_STATES_RESPONSE:
            self.state.update(parse_states(msg.data))
            self._notify()

    async def close(self) -> None:
        if self.bar:
            await self.bar.disconnect()


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    conn = BarConnection(hass, entry.data[CONF_ADDRESS])
    try:
        await conn.ensure_connected()
    except Exception as err:  # noqa: BLE001
        raise ConfigEntryNotReady(str(err)) from err
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = conn
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await hass.data[DOMAIN].pop(entry.entry_id).close()
    return ok
