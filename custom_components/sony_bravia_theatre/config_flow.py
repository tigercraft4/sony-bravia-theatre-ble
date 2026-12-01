from __future__ import annotations

from typing import Any

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS

from .const import DOMAIN
from .sony_bt import SONY_COMPANY_ID, parse_adv


class SonyBraviaTheatreFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._info: BluetoothServiceInfoBleak | None = None

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        adv = parse_adv(discovery_info.manufacturer_data.get(SONY_COMPANY_ID, b""))
        if not adv or not adv.get("tandem_ssh_over_ble"):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._info = discovery_info
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._info
        if user_input is not None:
            return self.async_create_entry(title=self._info.name or "BRAVIA Theatre",
                                           data={CONF_ADDRESS: self._info.address})
        self._set_confirm_only()
        return self.async_show_form(step_id="confirm", description_placeholders={"name": self._info.name})
