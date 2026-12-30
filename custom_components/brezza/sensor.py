"""Brezza sensors and the make_bottle action."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers import config_validation as cv, entity_platform

from .const import (
    ATTR_BOTTLE_ID,
    ATTR_SIZE,
    ATTR_TEMPERATURE,
    ATTR_WATER_ONLY,
    MAX_OUNCES,
    MIN_OUNCES,
    TEMPERATURES,
)
from .entity import BrezzaEntity
from .machine import BLOCKING_ALERTS

STATE_ICONS = {
    "requesting_bottle": "mdi:transfer-down",
    "making_bottle": "mdi:transfer-down",
    "full_bottle": "mdi:cup",
    "funnel_cleaning": "mdi:liquid-spot",
    "funnel_missing": "mdi:filter-off-outline",
    "lid_open": "mdi:projector-screen-variant-off-outline",
    "low_water": "mdi:water-off",
    "no_bottle": "mdi:cup-off-outline",
    "ready": "mdi:cup-outline",
}

MAKE_BOTTLE_SCHEMA = {
    vol.Exclusive(ATTR_BOTTLE_ID, "bottle"): cv.positive_int,
    vol.Exclusive(ATTR_SIZE, "bottle"): vol.All(
        vol.Coerce(int), vol.Range(min=MIN_OUNCES, max=MAX_OUNCES)
    ),
    vol.Optional(ATTR_TEMPERATURE): vol.In(list(TEMPERATURES.values())),
    vol.Optional(ATTR_WATER_ONLY, default=False): cv.boolean,
}


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the sensors."""
    async_add_entities(
        cls(machine)
        for machine in entry.runtime_data
        for cls in (
            BrezzaSensor,
            BrezzaTemperatureSetting,
            BrezzaPowderSetting,
            BrezzaLastBottle,
        )
    )
    platform = entity_platform.async_get_current_platform()
    for action in ("make_bottle", "turn_on"):
        platform.async_register_entity_service(
            action, MAKE_BOTTLE_SCHEMA, "async_make_bottle"
        )


class BrezzaSensor(BrezzaEntity, SensorEntity):
    """The overall machine state."""

    _attr_name = None
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(STATE_ICONS)

    def __init__(self, machine):
        """Initialize, keeping the unique ID used by version 1.0."""
        super().__init__(machine, "status")
        self._attr_unique_id = machine.device_id

    @property
    def native_value(self) -> str:
        """Return the state."""
        return self.machine.state

    @property
    def assumed_state(self) -> bool:
        """Whether the state is a request the machine has not confirmed."""
        return self.machine.requested

    @property
    def icon(self) -> str:
        """Return an icon for the state."""
        return STATE_ICONS[self.machine.state]

    @property
    def extra_state_attributes(self) -> dict:
        """Return settings, alerts and saved bottles."""
        settings = self.machine.settings
        attrs = {
            "temperature": settings.get("temperature"),
            "powder": settings.get("powder"),
            "volume": settings.get("volume"),
            "volume_unit": settings.get("volumeUnit"),
            "making_bottle": self.machine.making,
            "water_only": settings.get("waterOnly"),
        }
        for name, key in BLOCKING_ALERTS.items():
            attrs[name] = bool(self.machine.alert(key))
        for preset in self.machine.presets.values():
            attrs[f"bottle_{preset.id}"] = preset.summary
        return attrs

    async def async_make_bottle(self, **kwargs) -> None:
        """Handle the make_bottle and turn_on actions."""
        await self.machine.async_make_bottle(**kwargs)


class BrezzaTemperatureSetting(BrezzaEntity, SensorEntity):
    """The temperature setting on the machine; not a measurement."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(TEMPERATURES.values())

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "temperature_setting")

    @property
    def native_value(self) -> str | None:
        """Return the setting."""
        return TEMPERATURES.get(self.machine.settings.get("temperature"))


class BrezzaPowderSetting(BrezzaEntity, SensorEntity):
    """The powder setting on the machine."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "powder_setting")

    @property
    def native_value(self) -> int | None:
        """Return the setting."""
        return self.machine.settings.get("powder")


class BrezzaLastBottle(BrezzaEntity, SensorEntity):
    """When the last bottle was made."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "last_bottle")

    @property
    def native_value(self):
        """Return the completion time."""
        return self.machine.last_bottle_time

    @property
    def extra_state_attributes(self) -> dict:
        """Describe the bottle."""
        bottle = self.machine.last_bottle or {}
        return {
            "volume": bottle.get("volume"),
            "volume_unit": bottle.get("volumeUnit"),
            "temperature": TEMPERATURES.get(bottle.get("temperature")),
            "powder": bottle.get("powderSetting"),
            "water_only": bottle.get("waterOnly"),
        }
