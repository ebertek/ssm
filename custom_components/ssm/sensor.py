"""Ambient gamma, clear-sky UV, and SSM sun-exposure sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Exposure
from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import Snapshot, SSMConfigEntry, SSMCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class Reading:
    """The sensor state and its compatible, source-specific attributes."""

    value: int | float | None
    attributes: dict[str, object]
    icon: str | None = None


def _radiation(data: Snapshot) -> Reading | None:
    if (reading := data.radiation.value) is None:
        return None
    return Reading(
        value=reading.value,
        attributes={
            "min_level": reading.minimum,
            "max_level": reading.maximum,
            "avg_level": reading.average,
            "last_updated": reading.observed_at.isoformat(),
        },
    )


_UV_BANDS = (
    (11, "extreme", "mdi:fire"),
    (8, "very_high", "mdi:weather-sunny-alert"),
    (6, "high", "mdi:weather-sunny"),
    (3, "moderate", "mdi:weather-partly-cloudy"),
)


def _uv_band(value: float | None) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    for limit, risk, icon in _UV_BANDS:
        if value >= limit:
            return risk, icon
    return (
        ("low", "mdi:weather-sunny-off") if value > 0 else ("none", "mdi:weather-night")
    )


def _uv(data: Snapshot) -> Reading | None:
    if (reading := data.uv.value) is None:
        return None
    return Reading(
        value=reading.value,
        icon=_uv_band(reading.value)[1],
        attributes={
            "current_uv": reading.value,
            "max_uv_today": reading.today.peak,
            "max_uv_time": reading.today.peak_time,
            "max_uv_tomorrow": reading.tomorrow_peak,
            "hourly_forecast": [
                {"time": f"{hour:02d}:00", "uv_index": uv}
                for hour, uv in enumerate(reading.today.hourly)
            ],
            "risk_level": _uv_band(reading.today.peak)[0],
            "last_updated": reading.collected_at.isoformat(),
            "forecast_hour": reading.valid_at.isoformat(),
        },
    )


def _minutes(exposure: Exposure | None) -> int | float | None:
    return exposure.minutes if exposure else None


def _sun_time(data: Snapshot) -> Reading | None:
    location, index = data.sun_location.value, data.sun_index.value
    primary = location or index
    if primary is None or data.sun_hour is None:
        return None
    return Reading(
        value=primary.direct.minutes,
        attributes={
            "shade_direct_sun": location.direct.minutes if location else None,
            "shade_partial": _minutes(location.partial) if location else None,
            "shade_full": _minutes(location.full) if location else None,
            "i_shade_direct_sun": index.direct.minutes if index else None,
            "i_shade_partial": _minutes(index.partial) if index else None,
            "i_shade_full": _minutes(index.full) if index else None,
            "rest_of_day": primary.direct.rest_of_day,
            "calculation_method": "historical_location"
            if location
            else "forecast_uv_index",
            "last_updated": data.sun_hour.isoformat(),
        },
    )


@dataclass(frozen=True, kw_only=True)
class SSMSensorDescription(SensorEntityDescription):
    """Describe an SSM sensor, its legacy ID, and its reading."""

    object_id: str
    read: Callable[[Snapshot], Reading | None]


_RADIATION = SSMSensorDescription(
    key="radiation",
    translation_key="radiation_level",
    object_id="radiation_level",
    native_unit_of_measurement="nSv/h",
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=0,
    read=_radiation,
)
_UV = SSMSensorDescription(
    key="uv_index",
    translation_key="uv_index",
    object_id="uv_index",
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=2,
    read=_uv,
)
_SUN_TIME = SSMSensorDescription(
    key="sun_time",
    translation_key="min_soltid",
    object_id="min_soltid",
    native_unit_of_measurement=UnitOfTime.MINUTES,
    device_class=SensorDeviceClass.DURATION,
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=0,
    read=_sun_time,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SSMConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities for the selected feeds, including currently unavailable feeds."""
    coordinator = entry.runtime_data
    settings = coordinator.settings
    device_info = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        entry_type=DeviceEntryType.SERVICE,
        name=settings.name,
        manufacturer=MANUFACTURER,
        model=MODEL,
    )
    descriptions: list[SSMSensorDescription] = []
    if settings.station:
        descriptions.append(_RADIATION)
    if settings.location:
        descriptions.append(_UV)
        if settings.skin_type:
            descriptions.append(_SUN_TIME)
    async_add_entities(
        SSMSensor(coordinator, description, entry.entry_id, device_info)
        for description in descriptions
    )


class SSMSensor(CoordinatorEntity[SSMCoordinator], SensorEntity):
    """Expose one source without tying its availability to another source."""

    entity_description: SSMSensorDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset(
        {"last_updated", "forecast_hour", "hourly_forecast"}
    )

    def __init__(
        self,
        coordinator: SSMCoordinator,
        description: SSMSensorDescription,
        entry_id: str,
        device_info: DeviceInfo,
    ) -> None:
        """Keep the original entity and device registry identity."""
        super().__init__(coordinator, context=description.key)
        self.entity_description = description
        self._attr_unique_id = f"{entry_id}_{description.key}"
        self._attr_device_info = device_info
        self._reading = description.read(coordinator.data)

    @property
    def suggested_object_id(self) -> str:
        """Suggest the same IDs for fresh installs across all languages."""
        return self.entity_description.object_id

    @callback
    def _handle_coordinator_update(self) -> None:
        self._reading = (
            self.entity_description.read(self.coordinator.data)
            if self.coordinator.last_update_success
            else None
        )
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Report whether this source produced a usable or qualitative result."""
        return super().available and self._reading is not None

    @property
    def native_value(self) -> int | float | None:
        """Return the measurement with its original native unit."""
        return reading.value if (reading := self._reading) else None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Retain the established attributes and source timestamps."""
        return reading.attributes if (reading := self._reading) else None

    @property
    def icon(self) -> str | None:
        """Show the current UV band, falling back to the translated icon."""
        return reading.icon if (reading := self._reading) else None
