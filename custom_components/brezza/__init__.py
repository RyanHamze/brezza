"""Brezza integration for Home Assistant."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .api import BrezzaAuthError, BrezzaClient, BrezzaError
from .const import CONF_REFRESH_TOKEN, DOMAIN
from .machine import BrezzaMachine

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SELECT, Platform.SENSOR]

type BrezzaConfigEntry = ConfigEntry[list[BrezzaMachine]]


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


async def async_setup_entry(hass: HomeAssistant, entry: BrezzaConfigEntry) -> bool:
    """Set up Brezza from a config entry."""

    @callback
    def save_token(token: str) -> None:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_REFRESH_TOKEN: token}
        )

    client = BrezzaClient(
        async_get_clientsession(hass), entry.data[CONF_REFRESH_TOKEN], save_token
    )
    store = _store(hass, entry)
    saved = await store.async_load() or {}
    try:
        machines = [
            BrezzaMachine(hass, entry, client, store, saved, data)
            for data in await client.get_devices()
        ]
        for machine in machines:
            await machine.async_refresh()
    except BrezzaAuthError as err:
        raise ConfigEntryAuthFailed from err
    except BrezzaError as err:
        raise ConfigEntryNotReady(str(err)) from err

    entry.runtime_data = machines
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    for machine in machines:
        entry.async_create_background_task(
            hass, machine.async_listen(), "brezza_listen"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BrezzaConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        for machine in entry.runtime_data:
            await machine.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: BrezzaConfigEntry) -> None:
    """Delete what was remembered about the machines."""
    await _store(hass, entry).async_remove()
