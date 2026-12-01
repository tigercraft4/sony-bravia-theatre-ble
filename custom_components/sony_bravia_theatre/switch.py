"""Interruptores da barra: sound field, voice mode, night mode (PROTOCOL.md §7.3)."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import BarConnection, SonyConfigEntry
from .const import K_NIGHT, K_SOUND_FIELD, K_VOICE
from .entity import BarEntity

SWITCHES = [(K_SOUND_FIELD, "Sound field", "mdi:surround-sound"),
            (K_VOICE, "Voice mode", "mdi:account-voice"),
            (K_NIGHT, "Night mode", "mdi:weather-night")]


async def async_setup_entry(hass: HomeAssistant, entry: SonyConfigEntry, add: AddEntitiesCallback) -> None:
    add([BarSwitch(entry.runtime_data, *s) for s in SWITCHES])


class BarSwitch(BarEntity, SwitchEntity):
    _key: str

    def __init__(self, conn: BarConnection, key: str, name: str, icon: str) -> None:
        super().__init__(conn, key)
        self._attr_name, self._attr_icon = name, icon

    @property
    def is_on(self) -> bool | None:
        return self._conn.state.get(self._key)

    async def async_turn_on(self, **kwargs) -> None:
        await self._conn.async_set(self._key, 1)

    async def async_turn_off(self, **kwargs) -> None:
        await self._conn.async_set(self._key, 0)
