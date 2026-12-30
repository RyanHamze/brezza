"""Brezza alerts."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)

from .entity import BrezzaEntity

PROBLEM = BinarySensorDeviceClass.PROBLEM
RUNNING = BinarySensorDeviceClass.RUNNING

ALERTS = {
    "funnel_cleaning_needed": ("funnelCleaningNeeded", PROBLEM),
    "funnel_missing": ("funnelOut", PROBLEM),
    "lid_open": ("lidOpen", PROBLEM),
    "low_water": ("lowWater", PROBLEM),
    "bottle_missing": ("bottleMissing", PROBLEM),
    "heating": ("tempHeating", RUNNING),
    "cooling": ("tempCooling", RUNNING),
}


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the alerts."""
    async_add_entities(
        BrezzaAlert(machine, key) for machine in entry.runtime_data for key in ALERTS
    )


class BrezzaAlert(BrezzaEntity, BinarySensorEntity):
    """One alert reported by the machine."""

    def __init__(self, machine, key):
        """Initialize."""
        super().__init__(machine, key)
        self._alert, self._attr_device_class = ALERTS[key]

    @property
    def is_on(self) -> bool | None:
        """Whether the alert is active; None if it is not reported."""
        return self.machine.alert(self._alert)
