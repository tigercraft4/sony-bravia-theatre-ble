"""Base comum às entidades da barra."""
from __future__ import annotations

from homeassistant.helpers.entity import Entity

from . import BarConnection


class BarEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, conn: BarConnection, key: str | None) -> None:
        self._conn, self._key = conn, key
        self._attr_unique_id = f"{conn.device_id}_{key}" if key else conn.device_id
        self._attr_device_info = conn.device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._conn.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        if not self._conn.available:
            return False
        # <chave>A = disponível (ex.: night mode indisponível com certas fontes)
        return self._key is None or self._conn.state.get(f"{self._key}A", True) is not False
