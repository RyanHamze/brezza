"""Brezza buttons."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .api import BrezzaError
from .const import DOMAIN
from .entity import BrezzaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the buttons."""
    async_add_entities(
        cls(machine)
        for machine in entry.runtime_data
        for cls in (BrezzaMakeButton, BrezzaRefreshButton)
    )


class BrezzaMakeButton(BrezzaEntity, ButtonEntity):
    """Makes the bottle picked with the selectors."""

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "make_bottle")

    async def async_press(self) -> None:
        """Make the bottle."""
        machine = self.machine
        if machine.size is None or machine.temperature is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="nothing_chosen"
            )
        await machine.async_make_bottle(
            size=machine.size,
            temperature=machine.temperature,
            water_only=machine.water_only,
        )


class BrezzaRefreshButton(BrezzaEntity, ButtonEntity):
    """Reads saved bottles again after a change in the app."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, machine):
        """Initialize."""
        super().__init__(machine, "refresh")

    async def async_press(self) -> None:
        """Refresh."""
        try:
            await self.machine.async_refresh_or_reauth()
        except BrezzaError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
