"""Níveis do subwoofer e das traseiras (-10..+10, PROTOCOL.md §7.3)."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import BarConnection, SonyConfigEntry
from .const import K_REAR, K_SUB
from .entity import BarEntity

NUMBERS = [(K_SUB, "Subwoofer level", "mdi:speaker"),
           (K_REAR, "Rear level", "mdi:surround-sound-5-1")]


async def async_setup_entry(hass: HomeAssistant, entry: SonyConfigEntry, add: AddEntitiesCallback) -> None:
    add([BarLevel(entry.runtime_data, *n) for n in NUMBERS])


class BarLevel(BarEntity, NumberEntity):
    _key: str
    _attr_native_min_value = -10
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, conn: BarConnection, key: str, name: str, icon: str) -> None:
        super().__init__(conn, key)
        self._attr_name, self._attr_icon = name, icon

    @property
    def native_value(self) -> float | None:
        return self._conn.state.get(self._key)

    async def async_set_native_value(self, value: float) -> None:
        await self._conn.async_set(self._key, int(value))
