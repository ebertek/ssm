"""Client and response contracts for the public SSM map and web tools."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from statistics import mean
from time import monotonic
from typing import cast
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, ClientTimeout
from yarl import URL

from .const import (
    RADIATION_HISTORY_URL,
    RADIATION_STATIONS_URL,
    RADIATION_WINDOW,
    STOCKHOLM,
    SUN_TIME_CALCULATE_URL,
    SUN_TIME_CALCULATE_WITH_INDEX_URL,
    UV_INDEX_URL,
    UV_MAX_AGE,
    LocationDescription,
)

_TIMEOUT = ClientTimeout(total=10, connect=5)
_MAX_BYTES = 64 * 1024
_SHADOWS = ("i direkt solljus", "i lite skugga", "i mycket skugga")


class SSMError(Exception):
    """Report a safe, actionable error category without request details."""

    def __init__(self, category: str, *, status: int | None = None) -> None:
        """Store only data safe for logs and diagnostics."""
        self.category = category
        self.status = status
        super().__init__(f"{category} (HTTP {status})" if status else category)


@dataclass(frozen=True, slots=True)
class Radiation:
    """An hourly dose rate and summary of the recent window in nSv/h."""

    observed_at: datetime
    value: int
    minimum: int
    maximum: int
    average: int


@dataclass(frozen=True, slots=True)
class Station:
    """Current public map metadata for one station."""

    identifier: str
    name: str
    observed_at: datetime | None
    latest: float | None


@dataclass(frozen=True, slots=True)
class UvDay:
    """Hourly clear-sky forecast in the fixed offset requested from SSM."""

    day: date
    hourly: tuple[float | None, ...]
    peak: float | None
    peak_time: str | None


@dataclass(frozen=True, slots=True)
class UvForecast:
    """The SSM forecast and its source collection time in UTC."""

    collected_at: datetime
    days: tuple[UvDay, ...]

    def current(self, now: datetime) -> UvReading:
        """Select by date and hour, retaining a genuine forecast zero."""
        local_time = now.astimezone(STOCKHOLM)
        today = next((day for day in self.days if day.day == local_time.date()), None)
        if now - self.collected_at > UV_MAX_AGE:
            raise SSMError("stale_forecast")
        if today is None or local_time.hour >= len(today.hourly):
            raise SSMError("missing_forecast_hour")
        value = today.hourly[local_time.hour]
        if value is None:
            raise SSMError("missing_forecast_hour")
        tomorrow = local_time.date() + timedelta(days=1)
        return UvReading(
            value,
            self.collected_at,
            hour_start(now),
            today,
            next((day.peak for day in self.days if day.day == tomorrow), None),
        )


@dataclass(frozen=True, slots=True)
class UvReading:
    """The forecast for the current hour and its daily context."""

    value: float
    collected_at: datetime
    valid_at: datetime
    today: UvDay
    tomorrow_peak: float | None


@dataclass(frozen=True, slots=True)
class Exposure:
    """One duration estimate or SSM's qualitative rest-of-day result."""

    minutes: int | float | None
    rest_of_day: bool


@dataclass(frozen=True, slots=True)
class SunTimes:
    """Estimates in direct sun, partial shade, and full shade."""

    direct: Exposure
    partial: Exposure | None
    full: Exposure | None


def hour_start(now: datetime) -> datetime:
    """Return the start of this absolute hour, including both repeated hours."""
    return now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def uv_offset(now: datetime) -> int:
    """Return SSM's inverted UTC offset for the selected Swedish hour."""
    offset = now.astimezone(STOCKHOLM).utcoffset()
    assert offset is not None
    return -int(offset.total_seconds() // 3600)


def _mapping(value: object) -> dict[str, object]:
    """Get JSON object members without propagating untyped values."""
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _items(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def number(value: object) -> float | None:
    """Accept finite, nonnegative JSON numbers and legacy numeric strings."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        result = float(value)
    except ValueError, OverflowError:
        return None
    return result if math.isfinite(result) and result >= 0 else None


def _datetime(value: object) -> datetime | None:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return None


def parse_radiation(payload: object, now: datetime) -> Radiation:
    """Read fresh hourly observations, independent of upstream ordering."""
    data = _mapping(payload)
    if data.get("resolution") != "Hour" or not isinstance(data.get("values"), list):
        raise SSMError("invalid_radiation_response")
    start = (now - RADIATION_WINDOW).timestamp() * 1000
    end = now.timestamp() * 1000
    samples: dict[float, float] = {}
    for pair in _items(data.get("values")):
        row = _items(pair)
        if len(row) != 2:
            continue
        epoch, value = number(row[0]), number(row[1])
        if epoch is not None and value is not None and start <= epoch <= end:
            # Convert from the map's µSv/h without rounding the summary inputs.
            converted = value * 1000
            if math.isfinite(converted):
                samples[epoch] = converted
    if not samples:
        raise SSMError("no_recent_observation")
    latest = max(samples)
    return Radiation(
        datetime.fromtimestamp(latest / 1000, UTC),
        round(samples[latest]),
        round(min(samples.values())),
        round(max(samples.values())),
        round(mean(samples.values())),
    )


def parse_stations(payload: object) -> tuple[Station, ...]:
    """Read the map's public station identifiers and latest-value metadata."""
    stations: list[Station] = []
    for row in _items(payload):
        item = _mapping(row)
        location = _mapping(item.get("location"))
        identifier, name = location.get("locationId"), location.get("name")
        if type(identifier) is not int or not isinstance(name, str) or not name:
            continue
        latest = _mapping(item.get("latest"))
        when = _datetime(latest.get("date"))
        stations.append(
            Station(
                str(identifier),
                name,
                when.astimezone(UTC) if when and when.tzinfo else None,
                number(latest.get("value")),
            )
        )
    if not stations:
        raise SSMError("invalid_station_catalog")
    return tuple(stations)


def parse_uv(payload: object, location: str, now: datetime) -> UvForecast:
    """Decode the date-labelled, fixed-offset clear-sky forecast."""
    response = _mapping(_mapping(payload).get("response"))
    site = _mapping(response.get("location"))
    collected = _datetime(response.get("collectedAt"))
    if site.get("name") != location or collected is None:
        raise SSMError("invalid_uv_response")
    # SSM's JavaScript interprets an unqualified collection time as UTC.
    collected = collected.replace(tzinfo=collected.tzinfo or UTC).astimezone(UTC)
    if collected > now + timedelta(minutes=10):
        raise SSMError("invalid_forecast_timestamp")
    days: list[UvDay] = []
    for item in _items(site.get("date")):
        row = _mapping(item)
        day = _datetime(row.get("date"))
        hourly = _items(row.get("hourlyUvIndex"))
        if day is None or not 1 <= len(hourly) <= 25:
            continue
        peak_time = _datetime(row.get("maxUvIndexTime"))
        # Some responses include the next midnight as a chart endpoint.
        days.append(
            UvDay(
                day.date(),
                tuple(number(value) for value in hourly[:24]),
                number(row.get("maxUvIndex")),
                peak_time.strftime("%H:%M") if peak_time else None,
            )
        )
    if not days:
        raise SSMError("invalid_uv_response")
    return UvForecast(collected, tuple(days))


def parse_sun_times(payload: object) -> SunTimes:
    """Read published durations, keeping qualitative results separate."""
    result = _mapping(_mapping(payload).get("result"))
    times: dict[str, Exposure] = {}
    for item in _items(result.get("safeTimeResults")):
        row = _mapping(item)
        shadow = row.get("shadowDescription")
        if (
            not isinstance(shadow, str)
            or (shadow := shadow.strip().lower()) not in _SHADOWS
        ):
            continue
        if row.get("restOfDay") is True:
            times[shadow] = Exposure(None, True)
            continue
        minutes = number(row.get("safeTime"))
        hours_part = number(row.get("safeTimeHours"))
        minutes_part = number(row.get("safeTimeMinutes"))
        if (
            row.get("restOfDay") is False
            and minutes is not None
            and hours_part is not None
            and minutes_part is not None
            and minutes == hours_part * 60 + minutes_part
        ):
            times[shadow] = Exposure(
                int(minutes) if minutes.is_integer() else minutes, False
            )
    direct, partial, full = (times.get(shadow) for shadow in _SHADOWS)
    if direct is None:
        raise SSMError("invalid_sun_time_response")
    return SunTimes(direct, partial, full)


def _retry_after(header: str | None) -> float:
    """Accept both HTTP Retry-After formats with a bounded delay."""
    try:
        delay = int(header or "")
    except ValueError:
        try:
            date_value = parsedate_to_datetime(header or "").replace(tzinfo=UTC)
            delay = int((date_value - datetime.now(UTC)).total_seconds())
        except ValueError, OverflowError:
            return 15 * 60
    return max(0, min(delay, 24 * 3600))


class SSMClient:
    """Perform bounded requests with the caller's TLS-validating session."""

    def __init__(self, session: ClientSession) -> None:
        """Use a shared session owned by Home Assistant."""
        self._session = session
        self._retry_at: dict[str, float] = {}

    async def radiation(self, station: str, now: datetime) -> Radiation:
        """Fetch the most recent four hours of hourly gamma measurements."""
        payload = await self._request(
            RADIATION_HISTORY_URL,
            params={
                "locationId": station,
                "start": str(int((now - RADIATION_WINDOW).timestamp() * 1000)),
                "end": str(int(now.timestamp() * 1000)),
            },
        )
        return parse_radiation(payload, now)

    async def stations(self) -> tuple[Station, ...]:
        """Get station metadata from the official map."""
        return parse_stations(await self._request(RADIATION_STATIONS_URL))

    async def uv(self, location: str, now: datetime) -> UvForecast:
        """Fetch the UV forecast expressed in the current Swedish offset."""
        url = UV_INDEX_URL.format(location=quote(location, safe=""))
        payload = await self._request(url, params={"offset": str(uv_offset(now))})
        return parse_uv(payload, location, now)

    async def location_sun_time(
        self, location: LocationDescription, skin_type: str, now: datetime
    ) -> SunTimes:
        """Fetch the historical-model estimate for a public location and hour."""
        local_time = now.astimezone(STOCKHOLM)
        return parse_sun_times(
            await self._request(
                SUN_TIME_CALCULATE_URL,
                body={
                    "skintypeId": int(skin_type),
                    "latitude": location["sun_time_latitude"],
                    "longitude": location["sun_time_longitude"],
                    "dateStr": local_time.date().isoformat(),
                    "hour": local_time.hour,
                },
            )
        )

    async def index_sun_time(self, index: int, skin_type: str) -> SunTimes:
        """Fetch SSM's fixed-index estimate using the existing integer input."""
        return parse_sun_times(
            await self._request(
                SUN_TIME_CALCULATE_WITH_INDEX_URL,
                body={"skintypeId": int(skin_type), "uvIndex": index},
            )
        )

    async def _request(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, str | int | float] | None = None,
    ) -> object:
        host = URL(url).host or ""
        if self._retry_at.get(host, 0) > monotonic():
            raise SSMError("retry_after")
        try:
            async with self._session.request(
                "POST" if body is not None else "GET",
                url,
                params=params,
                json=body,
                timeout=_TIMEOUT,
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    retry = response.headers.get("Retry-After")
                    if response.status == 429 or (response.status == 503 and retry):
                        self._retry_at[host] = monotonic() + _retry_after(retry)
                    raise SSMError("http_error", status=response.status)
                payload = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    payload.extend(chunk)
                    if len(payload) > _MAX_BYTES:
                        raise SSMError("response_too_large")
        except TimeoutError as err:
            raise SSMError("timeout") from err
        except ClientError as err:
            raise SSMError("connection_failed") from err
        try:
            return json.loads(payload)
        except (ValueError, RecursionError) as err:
            raise SSMError("invalid_json") from err
