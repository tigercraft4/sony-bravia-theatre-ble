"""Níveis do subwoofer e das traseiras (-10..+10, PROTOCOL.md §7.3)."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import BarConnection
from .const import DOMAIN, K_REAR, K_SUB

NUMBERS = [(K_SUB, "Subwoofer level", "mdi:speaker"),
           (K_REAR, "Rear level", "mdi:surround-sound-5-1")]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    conn = hass.data[DOMAIN][entry.entry_id]
    add([BarLevel(conn, entry, *n) for n in NUMBERS])


class BarLevel(NumberEntity):
    _attr_has_entity_name = True
    _attr_native_min_value = -10
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, conn: BarConnection, entry: ConfigEntry, key: str, name: str, icon: str) -> None:
        self._conn, self._key = conn, key
        self._attr_name, self._attr_icon = name, icon
        self._attr_unique_id = f"{entry.unique_id}_{key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._conn.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._conn.available and self._conn.state.get(f"{self._key}A", True) is not False

    @property
    def native_value(self) -> float | None:
        return self._conn.state.get(self._key)

    async def async_set_native_value(self, value: float) -> None:
        await (await self._conn.ensure_connected()).set(self._key, int(value))
