"""Export a narrow diagnostic report with no raw entry or API payloads."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import SSMConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SSMConfigEntry
) -> dict[str, object]:
    """Report source status and freshness without user or location identifiers."""
    integration = await async_get_integration(hass, DOMAIN)
    coordinator = getattr(entry, "runtime_data", None)
    snapshot = coordinator.last_snapshot if coordinator is not None else None
    report: dict[str, object] = {
        "integration_version": str(integration.version),
        "entry_version": f"{entry.version}.{entry.minor_version}",
        "entry_state": entry.state.value,
    }
    if coordinator is not None:
        report["last_successful_poll"] = (
            coordinator.last_success.isoformat() if coordinator.last_success else None
        )
    if snapshot is not None:
        radiation = snapshot.radiation.value
        uv = snapshot.uv.value
        report["radiation"] = {
            "available": radiation is not None,
            "error": snapshot.radiation.error,
            "observed_at": radiation.observed_at.isoformat() if radiation else None,
        }
        report["uv"] = {
            "available": uv is not None,
            "error": snapshot.uv.error,
            "collected_at": uv.collected_at.isoformat() if uv else None,
            "forecast_hour": uv.valid_at.isoformat() if uv else None,
        }
        report["sun_time"] = {
            "location_available": snapshot.sun_location.value is not None,
            "location_error": snapshot.sun_location.error,
            "index_available": snapshot.sun_index.value is not None,
            "index_error": snapshot.sun_index.error,
        }
    return report
