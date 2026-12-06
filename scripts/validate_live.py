"""Opt-in contract checks against public SSM data, independent of CI fixtures."""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta
from statistics import mean
from typing import cast

from aiohttp import ClientSession

from custom_components.ssm.api import SSMClient, SSMError
from custom_components.ssm.const import (
    LOCATION_BY_ID,
    RADIATION_HISTORY_URL,
    RADIATION_WINDOW,
    STOCKHOLM,
    SUN_TIME_CALCULATE_URL,
    SUN_TIME_CALCULATE_WITH_INDEX_URL,
    UV_INDEX_URL,
)


class RecordingClient(SSMClient):
    """Retain the bounded responses for side-by-side validation."""

    responses: dict[str, object]

    def __init__(self, session: ClientSession) -> None:
        """Use a short-lived diagnostic session."""
        super().__init__(session)
        self.responses = {}

    async def _request(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, str | int | float] | None = None,
    ) -> object:
        result = await super()._request(url, params=params, body=body)
        self.responses[url] = result
        return result


def require(condition: bool, message: str) -> None:
    """Fail with context even when Python optimization is enabled."""
    if not condition:
        raise ValueError(message)


async def validate(station: str, location_id: str) -> None:
    """Check station metadata and compare parsed measurements with raw fields."""
    now = datetime.now(UTC)
    async with ClientSession(
        headers={"User-Agent": "SSM-HA-integration-validation/1"}
    ) as session:
        client = RecordingClient(session)
        stations = await client.stations()
        selected = next((item for item in stations if item.identifier == station), None)
        if selected is None or selected.latest is None or selected.observed_at is None:
            raise ValueError(
                "Selected station has no current measurement in the SSM map."
            )
        require(
            timedelta(0) <= now - selected.observed_at <= RADIATION_WINDOW,
            "The selected station's map measurement is outside the freshness window.",
        )
        print(
            f"PASS station catalog, {len(stations)} records, selected station {selected.name}"
        )
        gamma = await client.radiation(station, now)
        raw_gamma = cast(
            "dict[str, list[list[float]]]", client.responses[RADIATION_HISTORY_URL]
        )
        observations = {
            epoch: reading * 1000
            for epoch, reading in raw_gamma["values"]
            if (now - RADIATION_WINDOW).timestamp() * 1000
            <= epoch
            <= now.timestamp() * 1000
        }
        latest = max(observations)
        require(
            (gamma.value, gamma.minimum, gamma.maximum, gamma.average)
            == tuple(
                round(value)
                for value in (
                    observations[latest],
                    min(observations.values()),
                    max(observations.values()),
                    mean(observations.values()),
                )
            )
            and gamma.observed_at.timestamp() * 1000 == latest,
            "Gamma conversion, summary or observation timestamp differs from the map history.",
        )
        print(
            f"PASS gamma, {gamma.value} nSv/h, observation {gamma.observed_at.isoformat()}"
        )

        location = LOCATION_BY_ID[location_id]
        forecast = (await client.uv(location["api_name"], now)).current(now)
        uv_url_prefix = UV_INDEX_URL.split("{")[0]
        raw_uv = cast(
            "dict[str, dict[str, dict[str, list[dict[str, object]]]]]",
            next(
                raw
                for url, raw in client.responses.items()
                if url.startswith(uv_url_prefix)
            ),
        )
        local = now.astimezone(STOCKHOLM)
        today = next(
            day
            for day in raw_uv["response"]["location"]["date"]
            if str(day["date"]).startswith(local.date().isoformat())
        )
        raw_hourly = cast("list[float]", today["hourlyUvIndex"])
        require(
            forecast.value == raw_hourly[local.hour]
            and forecast.today.peak == today["maxUvIndex"],
            "UV forecast or daily peak differs from the raw local-date forecast.",
        )
        print(
            f"PASS UV index, {forecast.value:g}, collected {forecast.collected_at.isoformat()}, "
            f"hour {forecast.valid_at.isoformat()}"
        )

        # Use a fixed public comparison input even when current Swedish UV is zero.
        index = await client.index_sun_time(4, "2")
        compare_time(
            client.responses[SUN_TIME_CALCULATE_WITH_INDEX_URL],
            index.direct.minutes,
            False,
        )
        print(f"PASS SSM index calculator at UV 4, {index.direct.minutes} min")
        if "sun_time_latitude" in location and "sun_time_longitude" in location:
            by_location = await client.location_sun_time(location, "2", now)
            compare_time(
                client.responses[SUN_TIME_CALCULATE_URL],
                by_location.direct.minutes,
                by_location.direct.rest_of_day,
            )
            display = (
                "rest of day"
                if by_location.direct.rest_of_day
                else f"{by_location.direct.minutes} min"
            )
            print(f"PASS SSM location calculator, {display}")


def compare_time(raw: object, minutes: float | None, rest_of_day: bool) -> None:
    """Check numeric time against the fields used in the public SSM UI."""
    result = cast("dict[str, dict[str, list[dict[str, object]]]]", raw)
    direct = next(
        item
        for item in result["result"]["safeTimeResults"]
        if item["shadowDescription"] == "i direkt solljus"
    )
    require(direct["restOfDay"] is rest_of_day, "SSM rest-of-day presentation changed.")
    if rest_of_day:
        require(minutes is None, "A qualitative result must not produce minutes.")
    else:
        hours = cast("int", direct["safeTimeHours"])
        mins = cast("int", direct["safeTimeMinutes"])
        require(
            minutes == direct["safeTime"] == 60 * hours + mins,
            "The estimate differs from the duration displayed by SSM.",
        )


def main() -> int:
    """Run only when the caller specifically opts in to network requests."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Allow the public SSM requests."
    )
    parser.add_argument(
        "--station", default="1", help="Public gamma station ID (default: Sala)."
    )
    parser.add_argument(
        "--location", choices=LOCATION_BY_ID, default="sverige-stockholm"
    )
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to perform the public requests.")
    try:
        asyncio.run(validate(args.station, args.location))
    except (SSMError, ValueError, LookupError, TypeError) as err:
        print(f"FAIL SSM contract: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
