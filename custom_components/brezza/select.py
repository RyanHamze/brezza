"""Choices for the next bottle."""

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import MAX_OUNCES, MIN_OUNCES, TEMPERATURES
from .entity import BrezzaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the selectors."""
    async_add_entities(
        cls(machine)
        for machine in entry.runtime_data
        for cls in (BrezzaSize, BrezzaTemperature, BrezzaType)
    )


class BrezzaSelect(BrezzaEntity, SelectEntity, RestoreEntity):
    """A choice kept in Home Assistant until Make bottle is pressed."""

    @property
    def available(self) -> bool:
        """Choosing works even when the machine is offline."""
        return True

    async def async_added_to_hass(self) -> None:
        """Restore the last choice."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self.options:
            self._choose(last.state)

    async def async_select_option(self, option: str) -> None:
        """Change the choice. This does not start the machine."""
        self._choose(option)
        self.machine.async_notify()

    def _choose(self, option: str) -> None:
        raise NotImplementedError


class BrezzaSize(BrezzaSelect):
    """Ounces of water."""

    _attr_options = [f"{ounces} oz" for ounces in range(MIN_OUNCES, MAX_OUNCES + 1)]

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "bottle_size")

    @property
    def current_option(self) -> str | None:
        """Return the chosen size."""
        return f"{self.machine.size} oz" if self.machine.size else None

    def _choose(self, option: str) -> None:
        self.machine.size = int(option.split()[0])


class BrezzaTemperature(BrezzaSelect):
    """Water temperature."""

    _attr_options = list(TEMPERATURES.values())

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "water_temperature")

    @property
    def current_option(self) -> str | None:
        """Return the chosen temperature."""
        return self.machine.temperature

    def _choose(self, option: str) -> None:
        self.machine.temperature = option


class BrezzaType(BrezzaSelect):
    """Formula or plain water."""

    _attr_options = ["formula", "water"]

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "bottle_type")

    @property
    def current_option(self) -> str:
        """Return the chosen type."""
        return "water" if self.machine.water_only else "formula"

    def _choose(self, option: str) -> None:
        self.machine.water_only = option == "water"
