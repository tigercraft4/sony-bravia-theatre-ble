"""media_player da barra (chaves de PROTOCOL.md §7.3)."""
from __future__ import annotations

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import BarConnection
from .const import DOMAIN, INPUTS, K_INPUT, K_MUTE, K_POWER, K_VOLUME, VOLUME_MAX


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([SonyBarMediaPlayer(hass.data[DOMAIN][entry.entry_id], entry)])


class SonyBarMediaPlayer(MediaPlayerEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_SET | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE | MediaPlayerEntityFeature.SELECT_SOURCE
    )
    _attr_source_list = list(INPUTS.values())

    def __init__(self, conn: BarConnection, entry: ConfigEntry) -> None:
        self._conn = conn
        self._attr_unique_id = entry.unique_id

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._conn.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._conn.available

    @property
    def state(self) -> MediaPlayerState | None:
        p = self._conn.state.get(K_POWER)
        return None if p is None else (MediaPlayerState.ON if p else MediaPlayerState.OFF)

    @property
    def volume_level(self) -> float | None:
        v = self._conn.state.get(K_VOLUME)
        return None if v is None else v / VOLUME_MAX

    @property
    def is_volume_muted(self) -> bool | None:
        return self._conn.state.get(K_MUTE)

    @property
    def source(self) -> str | None:
        return INPUTS.get(self._conn.state.get(K_INPUT))

    async def _set(self, key: str, value: int) -> None:
        bar = await self._conn.ensure_connected()
        await bar.set(key, value)

    async def async_turn_on(self) -> None:
        await self._set(K_POWER, 1)

    async def async_turn_off(self) -> None:
        await self._set(K_POWER, 0)

    async def async_mute_volume(self, mute: bool) -> None:
        await self._set(K_MUTE, int(mute))

    async def async_set_volume_level(self, volume: float) -> None:
        await self._set(K_VOLUME, round(volume * VOLUME_MAX))

    async def async_volume_up(self) -> None:
        await self._set(K_VOLUME, int(self._conn.state.get(K_VOLUME, 0)) + 1)

    async def async_volume_down(self) -> None:
        await self._set(K_VOLUME, max(0, int(self._conn.state.get(K_VOLUME, 0)) - 1))

    async def async_select_source(self, source: str) -> None:
        await self._set(K_INPUT, next(k for k, v in INPUTS.items() if v == source))
