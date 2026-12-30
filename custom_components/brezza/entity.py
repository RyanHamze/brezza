"""Shared entity base."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .machine import BrezzaMachine


class BrezzaEntity(Entity):
    """An entity belonging to a machine."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, machine: BrezzaMachine, key: str) -> None:
        """Initialize."""
        self.machine = machine
        self._attr_translation_key = key
        self._attr_unique_id = f"{machine.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, machine.device_id)},
            manufacturer="Baby Brezza",
            model="Formula Pro Advanced WiFi",
            name=machine.title,
        )

    @property
    def available(self) -> bool:
        """Whether the machine is online."""
        return self.machine.available

    async def async_added_to_hass(self) -> None:
        """Follow the machine."""
        await super().async_added_to_hass()
        self.async_on_remove(self.machine.async_add_listener(self.async_write_ha_state))
