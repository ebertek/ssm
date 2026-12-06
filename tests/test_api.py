"""Check the SSM client contract and transport failure handling."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from urllib.parse import parse_qs

import pytest
from aiohttp import ClientConnectorDNSError, ClientSession

from custom_components.ssm.api import (
    Exposure,
    SSMClient,
    SSMError,
    parse_radiation,
    parse_stations,
    parse_sun_times,
    parse_uv,
    uv_offset,
)
from custom_components.ssm.const import (
    LOCATION_BY_ID,
    SUN_TIME_CALCULATE_WITH_INDEX_URL,
)

from .conftest import GAMMA, NOW, UV, fixture


async def test_real_request_contract(healthy_http):
    """Use bounded query ranges, fixed locations and an injected session."""
    async with ClientSession() as session:
        client = SSMClient(session)
        radiation = await client.radiation("1", NOW)
        stations = await client.stations()
        uv = (await client.uv("Sverige (Stockholm)", NOW)).current(NOW)
        location = await client.location_sun_time(
            LOCATION_BY_ID["sverige-stockholm"], "2", NOW
        )
        index = await client.index_sun_time(5, "2")
        assert not session.closed
    assert (
        radiation.value,
        radiation.minimum,
        radiation.maximum,
        radiation.average,
    ) == (132, 130, 132, 131)
    assert radiation.observed_at == NOW.replace(minute=0)
    assert [(s.identifier, s.latest) for s in stations] == [
        ("1", 0.132),
        ("20", None),
        ("1279", 0.0915),
    ]
    assert uv.value == 5.04
    assert uv.tomorrow_peak == 5.0
    assert uv.today.peak_time == "13:00"
    assert uv.collected_at == datetime(2026, 7, 14, 5, 36, 8, tzinfo=UTC)
    assert location.direct.minutes == 30
    assert index.full.minutes == 210
    gamma_request, uv_request = [
        (url, calls[0][1])
        for (_, url), calls in healthy_http.requests.items()
        if url.query
    ]
    params = parse_qs(gamma_request[0].query_string)
    assert params["locationId"] == ["1"]
    assert int(params["end"][0]) - int(params["start"][0]) == 4 * 3600000
    assert uv_request[0].query["offset"] == "-2"
    assert all(
        not kw["allow_redirects"] and kw["timeout"].total == 10
        for calls in healthy_http.requests.values()
        for _, kw in calls
    )
    posts = [
        calls[0][1]["json"]
        for (method, _), calls in healthy_http.requests.items()
        if method == "POST"
    ]
    assert posts[0]["dateStr"] == "2026-07-14"
    assert posts[0]["hour"] == 13
    assert posts[1] == {"skintypeId": 2, "uvIndex": 5}


@pytest.mark.parametrize(
    "data",
    [
        [],
        None,
        {"resolution": "Day", "values": []},
        {"resolution": "Hour", "values": None},
    ],
)
def test_bad_radiation_envelope(data):
    with pytest.raises(SSMError, match="invalid_radiation_response"):
        parse_radiation(data, NOW)


@pytest.mark.parametrize(
    "data",
    [
        [],
        [None, []],
        [[0, 0]],
        [[1794444000000, 0.2]],
        [
            [int(NOW.timestamp() * 1000), value]
            for value in (None, float("nan"), "-inf", -1, True, "bad", 10**400, 1e307)
        ],
    ],
)
def test_no_recent_radiation(data):
    with pytest.raises(SSMError, match="no_recent_observation"):
        parse_radiation({"resolution": "Hour", "values": data}, NOW)


def test_zero_radiation_and_utc():
    time = datetime(2026, 10, 25, 1, 0, tzinfo=UTC)
    epoch = int(time.timestamp() * 1000)
    parsed = parse_radiation(
        {"resolution": "Hour", "values": [[epoch, "0"], [epoch + 1, 0.3]]}, time
    )
    assert parsed.value == 0
    assert parsed.observed_at == time


def test_catalog_discards_invalid_entries():
    with pytest.raises(SSMError, match="invalid_station_catalog"):
        parse_stations([{"location": {"locationId": True, "name": "Bad"}}])
    (station,) = parse_stations(
        [None, {"location": {"locationId": 7, "name": "Fårösund"}, "latest": {}}]
    )
    assert (station.identifier, station.observed_at, station.latest) == (
        "7",
        None,
        None,
    )


@pytest.mark.parametrize(
    "payload",
    [None, {"response": None}, {"response": {"collectedAt": "bad", "location": {}}}],
)
def test_invalid_uv(payload):
    with pytest.raises(SSMError, match="invalid_uv_response"):
        parse_uv(payload, "Sverige (Stockholm)", NOW)


def test_uv_malformed_days_and_missing_current_hour():
    payload = fixture("uv")
    date_list = payload["response"]["location"]["date"]
    date_list.insert(0, {"date": "invalid"})
    date_list[2]["hourlyUvIndex"][13] = None
    date_list[2]["maxUvIndexTime"] = "invalid"
    parsed = parse_uv(payload, "Sverige (Stockholm)", NOW)
    with pytest.raises(SSMError, match="missing_forecast_hour"):
        parsed.current(NOW)
    assert parsed.days[1].peak_time is None
    payload["response"]["location"]["date"] = [
        {"date": "2026-07-14T00:00:00", "hourlyUvIndex": []}
    ]
    with pytest.raises(SSMError, match="invalid_uv_response"):
        parse_uv(payload, "Sverige (Stockholm)", NOW)


def test_uv_zero_staleness_and_partial_forecast():
    now = datetime(2026, 7, 14, 22, tzinfo=UTC)
    payload = fixture("uv")
    parsed = parse_uv(payload, "Sverige (Stockholm)", now)
    zero = parsed.current(now)
    assert zero.value == 0
    assert zero.valid_at == now
    assert parsed.current(now + timedelta(days=1)).tomorrow_peak is None
    with pytest.raises(SSMError, match="missing_forecast_hour"):
        parsed.current(now + timedelta(days=1, hours=1))
    with pytest.raises(SSMError, match="stale_forecast"):
        parsed.current(now + timedelta(days=3))
    payload["response"]["collectedAt"] = "2026-07-16 05:36:08"
    with pytest.raises(SSMError, match="invalid_forecast_timestamp"):
        parse_uv(payload, "Sverige (Stockholm)", now)


@pytest.mark.parametrize(
    ("day", "offsets"), [("2026-03-29", (-1, -2)), ("2026-10-25", (-2, -1))]
)
def test_uv_dst(day, offsets):
    """Spring's missing hour and autumn's repeated hour have distinct UTC slots."""
    first = datetime.fromisoformat(day + "T00:00:00+00:00")
    second = first + timedelta(hours=1)
    assert (uv_offset(first), uv_offset(second)) == offsets
    payload = fixture("uv")
    payload["response"]["collectedAt"] = day + " 00:00:00"
    for row in payload["response"]["location"]["date"]:
        row["date"] = day + "T00:00:00"
    forecast = parse_uv(payload, "Sverige (Stockholm)", first)
    assert forecast.current(first).valid_at == first
    assert forecast.current(second).valid_at == second


def test_sun_time_inconsistent_parts_and_rest_of_day():
    data = fixture("sun_location")
    results = data["result"]["safeTimeResults"]
    results[1]["safeTime"] = 600
    results.extend([{}, {"shadowDescription": "ambiguous", "safeTime": 12}])
    assert parse_sun_times(data).partial is None
    assert parse_sun_times(fixture("sun_winter")).direct == Exposure(None, True)
    results[0]["safeTime"] = None
    with pytest.raises(SSMError, match="invalid_sun_time_response"):
        parse_sun_times(data)


@pytest.mark.parametrize(
    ("kwargs", "category"),
    [
        ({"status": 404}, "http_error"),
        ({"status": 302, "headers": {"Location": "https://example.com"}}, "http_error"),
        ({"status": 500}, "http_error"),
        ({"body": ""}, "invalid_json"),
        ({"body": "<html>"}, "invalid_json"),
        ({"body": "x" * 65537}, "response_too_large"),
        ({"exception": TimeoutError()}, "timeout"),
        (
            {"exception": ClientConnectorDNSError(None, OSError("DNS"))},
            "connection_failed",
        ),
    ],
)
async def test_http_failure_recovers(http, kwargs, category):
    http.get(GAMMA, **kwargs)
    http.get(GAMMA, payload=fixture("gamma"))
    async with ClientSession() as session:
        client = SSMClient(session)
        with pytest.raises(SSMError, match=category):
            await client.radiation("1", NOW)
        assert (await client.radiation("1", NOW)).value == 132


@pytest.mark.parametrize(
    ("status", "header", "seconds"),
    [
        (429, "20", 20),
        (429, None, 900),
        (503, format_datetime(NOW + timedelta(seconds=30), usegmt=True), 30),
        (429, "400000", 86400),
    ],
)
async def test_retry_after_limits_only_affected_host(
    http, clock, status, header, seconds
):
    http.get(UV, status=status, headers={"Retry-After": header} if header else {})
    http.get(UV, payload=fixture("uv"))
    http.get(GAMMA, payload=fixture("gamma"))
    async with ClientSession() as session:
        client = SSMClient(session)
        with pytest.raises(SSMError, match=str(status)):
            await client.uv("Sverige (Stockholm)", NOW)
        with pytest.raises(SSMError, match="retry_after"):
            await client.index_sun_time(4, "2")
        assert (await client.radiation("1", NOW)).value == 132
        clock.tick(timedelta(seconds=seconds))
        assert (await client.uv("Sverige (Stockholm)", NOW)).current(NOW).value == 5.04
    assert ("POST", SUN_TIME_CALCULATE_WITH_INDEX_URL) not in http.requests
