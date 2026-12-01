"""Interruptores da barra: sound field, voice mode, night mode (PROTOCOL.md §7.3)."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import BarConnection
from .const import DOMAIN, K_NIGHT, K_SOUND_FIELD, K_VOICE

SWITCHES = [(K_SOUND_FIELD, "Sound field", "mdi:surround-sound"),
            (K_VOICE, "Voice mode", "mdi:account-voice"),
            (K_NIGHT, "Night mode", "mdi:weather-night")]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    conn = hass.data[DOMAIN][entry.entry_id]
    add([BarSwitch(conn, entry, *s) for s in SWITCHES])


class BarSwitch(SwitchEntity):
    _attr_has_entity_name = True

    def __init__(self, conn: BarConnection, entry: ConfigEntry, key: str, name: str, icon: str) -> None:
        self._conn, self._key = conn, key
        self._attr_name, self._attr_icon = name, icon
        self._attr_unique_id = f"{entry.unique_id}_{key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._conn.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        # <chave>A = disponível (ex.: night mode indisponível com certas fontes)
        return self._conn.available and self._conn.state.get(f"{self._key}A", True) is not False

    @property
    def is_on(self) -> bool | None:
        return self._conn.state.get(self._key)

    async def _set(self, v: int) -> None:
        await (await self._conn.ensure_connected()).set(self._key, v)

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(1)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(0)
