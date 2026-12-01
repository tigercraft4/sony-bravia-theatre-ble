"""media_player da barra (chaves de PROTOCOL.md §7.3)."""
from __future__ import annotations

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SonyConfigEntry
from .const import INPUTS, K_INPUT, K_MUTE, K_POWER, K_VOLUME, VOLUME_MAX
from .entity import BarEntity


async def async_setup_entry(hass: HomeAssistant, entry: SonyConfigEntry, add: AddEntitiesCallback) -> None:
    add([SonyBarMediaPlayer(entry.runtime_data, None)])


class SonyBarMediaPlayer(BarEntity, MediaPlayerEntity):
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_SET | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE | MediaPlayerEntityFeature.SELECT_SOURCE
    )
    _attr_source_list = list(INPUTS.values())
    _attr_volume_step = 1 / VOLUME_MAX

    @property
    def state(self) -> MediaPlayerState | None:
        p = self._conn.state.get(K_POWER)
        return None if p is None else (MediaPlayerState.ON if p else MediaPlayerState.OFF)

    @property
    def volume_level(self) -> float | None:
        v = self._conn.state.get(K_VOLUME)
        return None if v is None else min(1.0, v / VOLUME_MAX)

    @property
    def is_volume_muted(self) -> bool | None:
        return self._conn.state.get(K_MUTE)

    @property
    def source(self) -> str | None:
        return INPUTS.get(self._conn.state.get(K_INPUT))

    @property
    def extra_state_attributes(self) -> dict:
        return {"volume_raw": self._conn.state.get(K_VOLUME), "firmware": self._conn.info.get("firmware")}

    async def async_turn_on(self) -> None:
        await self._conn.async_set(K_POWER, 1)

    async def async_turn_off(self) -> None:
        await self._conn.async_set(K_POWER, 0)

    async def async_mute_volume(self, mute: bool) -> None:
        await self._conn.async_set(K_MUTE, int(mute))

    async def async_set_volume_level(self, volume: float) -> None:
        await self._conn.async_set(K_VOLUME, round(volume * VOLUME_MAX))

    async def async_volume_up(self) -> None:
        await self._conn.async_set(K_VOLUME, min(VOLUME_MAX, int(self._conn.state.get(K_VOLUME, 0)) + 1))

    async def async_volume_down(self) -> None:
        await self._conn.async_set(K_VOLUME, max(0, int(self._conn.state.get(K_VOLUME, 0)) - 1))

    async def async_select_source(self, source: str) -> None:
        await self._conn.async_set(K_INPUT, next(k for k, v in INPUTS.items() if v == source))
