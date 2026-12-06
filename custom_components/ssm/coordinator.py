"""Schedule independent SSM sources and share their data across entities."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Radiation,
    SSMClient,
    SSMError,
    SunTimes,
    UvForecast,
    UvReading,
    hour_start,
    uv_offset,
)
from .config import Settings
from .const import (
    DOMAIN,
    LOCATION_BY_ID,
    POLL_INTERVAL,
    RADIATION_INTERVAL,
    SKIN_TYPE_IDS,
    STATION_BY_ID,
    UV_REFRESH_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
_INDEX_REFRESH_INTERVAL = timedelta(hours=24)

type SSMConfigEntry = ConfigEntry[SSMCoordinator]


@dataclass(frozen=True, slots=True)
class Source[T]:
    """The latest usable result or safe failure category of one source."""

    value: T | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """A poll result, including outages in individual feeds."""

    radiation: Source[Radiation]
    uv: Source[UvReading]
    sun_location: Source[SunTimes]
    sun_index: Source[SunTimes]
    sun_hour: datetime | None


class SSMCoordinator(DataUpdateCoordinator[Snapshot]):
    """Poll independently at each source's cadence on one listener schedule."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SSMConfigEntry,
        client: SSMClient,
        settings: Settings,
    ) -> None:
        """Create a listener-driven coordinator for this entry."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=POLL_INTERVAL,
            always_update=False,
        )
        self.settings = settings
        self._client = client
        self._radiation_result: Source[Radiation] = Source()
        self._next_radiation: datetime | None = None
        self._forecast: UvForecast | None = None
        self._forecast_offset: int | None = None
        self._next_forecast: datetime | None = None
        self._location_cache: tuple[datetime, SunTimes] | None = None
        self._index_cache: tuple[int, datetime, SunTimes] | None = None
        self._errors: dict[str, str] = {}
        self.last_success: datetime | None = None
        self.last_snapshot: Snapshot | None = None

    async def _read[T](
        self, source: str, fetch: Callable[[], Awaitable[T]]
    ) -> Source[T]:
        try:
            value = await fetch()
        except SSMError as err:
            if source not in self._errors:
                _LOGGER.warning("SSM %s unavailable: %s", source, err)
            self._errors[source] = err.category
            return Source(error=err.category)
        if self._errors.pop(source, None) is not None:
            _LOGGER.info("SSM %s recovered", source)
        return Source(value)

    async def _radiation(self, now: datetime) -> Source[Radiation]:
        station = self.settings.station
        if not station:
            return Source()
        if station not in STATION_BY_ID:
            return Source(error="invalid_station")
        if self._next_radiation is None or now >= self._next_radiation:
            self._radiation_result = await self._read(
                "radiation", lambda: self._client.radiation(station, now)
            )
            self._next_radiation = now + RADIATION_INTERVAL
        return self._radiation_result

    async def _uv_reading(self, api_name: str, now: datetime) -> UvReading:
        offset = uv_offset(now)
        if (
            self._forecast is None
            or self._forecast_offset != offset
            or self._next_forecast is None
            or now >= self._next_forecast
        ):
            self._forecast = await self._client.uv(api_name, now)
            self._forecast_offset = offset
            self._next_forecast = now + UV_REFRESH_INTERVAL
        try:
            return self._forecast.current(now)
        except SSMError:
            self._forecast = None
            raise

    async def _sun_times(
        self, uv: UvReading | None, now: datetime
    ) -> tuple[Source[SunTimes], Source[SunTimes]]:
        location_id, skin_type = self.settings.location, self.settings.skin_type
        location = LOCATION_BY_ID.get(location_id or "")
        location_result: Source[SunTimes] = Source()
        index_result: Source[SunTimes] = Source()
        if location is None or skin_type is None or skin_type not in SKIN_TYPE_IDS:
            return location_result, index_result

        hour = hour_start(now)
        if "sun_time_latitude" in location and "sun_time_longitude" in location:
            if self._location_cache and self._location_cache[0] == hour:
                location_result = Source(self._location_cache[1])
            else:
                location_result = await self._read(
                    "sun time by location",
                    lambda: self._client.location_sun_time(location, skin_type, now),
                )
                if location_result.value is not None:
                    self._location_cache = (hour, location_result.value)
        if uv is not None:
            index = round(uv.value)
            cached = self._index_cache
            if cached and cached[0] == index and now < cached[1]:
                index_result = Source(cached[2])
            else:
                index_result = await self._read(
                    "sun time by UV index",
                    lambda: self._client.index_sun_time(index, skin_type),
                )
                if index_result.value is not None:
                    self._index_cache = (
                        index,
                        now + _INDEX_REFRESH_INTERVAL,
                        index_result.value,
                    )
        return location_result, index_result

    async def _async_update_data(self) -> Snapshot:
        now = dt_util.utcnow()
        radiation = await self._radiation(now)
        uv: Source[UvReading] = Source()
        if self.settings.location:
            if location := LOCATION_BY_ID.get(self.settings.location):
                uv = await self._read(
                    "UV forecast", lambda: self._uv_reading(location["api_name"], now)
                )
            else:
                uv = Source(error="invalid_location")
        sun_location, sun_index = await self._sun_times(uv.value, now)
        any_sun = sun_location.value is not None or sun_index.value is not None
        snapshot = Snapshot(
            radiation, uv, sun_location, sun_index, hour_start(now) if any_sun else None
        )
        self.last_snapshot = snapshot
        if radiation.value is None and uv.value is None and not any_sun:
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="no_sources")
        self.last_success = now
        return snapshot
