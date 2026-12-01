from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import CONF_DEVICE_ID, DOMAIN
from .sony_bt import SONY_COMPANY_ID, parse_adv

DEFAULT_NAME = "BRAVIA Theatre System 6"


def _device_id(info: BluetoothServiceInfoBleak) -> str | None:
    adv = parse_adv(info.manufacturer_data.get(SONY_COMPANY_ID, b""))
    return adv["device_id"] if adv and adv.get("device_id") and adv.get("tandem_ssh_over_ble") else None


class SonyBraviaTheatreFlow(ConfigFlow, domain=DOMAIN):
    """unique_id = device-id do advertising. O endereço BLE é aleatório e roda (RPA)."""

    VERSION = 1

    def __init__(self) -> None:
        self._device_id: str | None = None
        self._found: dict[str, str] = {}

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        # Pelo HA chegam dois anúncios com endereços diferentes: o do cabeçalho Sony
        # (sem device-id) e o scan response com o bloco basic info (com device-id).
        # Só este último dá um id estável.
        device_id = _device_id(discovery_info)
        if device_id is None:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(device_id)
        self._abort_if_unique_id_configured()
        self._device_id = device_id
        self.context["title_placeholders"] = {"name": DEFAULT_NAME}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=DEFAULT_NAME, data={CONF_DEVICE_ID: self._device_id})
        self._set_confirm_only()
        return self.async_show_form(step_id="confirm", description_placeholders={"name": DEFAULT_NAME})

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_DEVICE_ID])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=DEFAULT_NAME, data={CONF_DEVICE_ID: user_input[CONF_DEVICE_ID]})
        current = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if (did := _device_id(info)) and did not in current:
                self._found[did] = f"{DEFAULT_NAME} ({info.rssi} dBm)"
        if not self._found:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema({vol.Required(CONF_DEVICE_ID): vol.In(self._found)}))
