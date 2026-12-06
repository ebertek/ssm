"""Integrate public data from the Swedish Radiation Safety Authority."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SSMClient
from .config import Settings
from .const import DOMAIN, LOCATION_BY_ID, STATION_BY_ID
from .coordinator import SSMConfigEntry, SSMCoordinator

_PLATFORMS = (Platform.SENSOR,)


async def async_setup_entry(hass: HomeAssistant, entry: SSMConfigEntry) -> bool:
    """Set up configured feeds and retry when all usable sources are down."""
    settings = Settings.from_mapping(entry.data | entry.options)
    if (
        settings.station not in STATION_BY_ID
        and settings.location not in LOCATION_BY_ID
    ):
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="invalid_settings"
        )
    coordinator = SSMCoordinator(
        hass, entry, SSMClient(async_get_clientsession(hass)), settings
    )
    entry.runtime_data = coordinator
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SSMConfigEntry) -> bool:
    """Unload the platform and release the coordinator's entity listeners."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
