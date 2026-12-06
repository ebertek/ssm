"""Exercise the actual HA setup, registry, polling and diagnostics paths."""

import json
from datetime import timedelta

import pytest
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryDisabler,
    ConfigEntryState,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.ssm.const import (
    DOMAIN,
    SUN_TIME_CALCULATE_URL,
    SUN_TIME_CALCULATE_WITH_INDEX_URL,
)
from custom_components.ssm.diagnostics import async_get_config_entry_diagnostics

from .conftest import GAMMA, UV, add_healthy_sources, fixture

DATA = {
    "name": "SSM",
    "station": "1",
    "location": "sverige-stockholm",
    "skin_type": "2",
}
LEGACY_ID = "cafefeed-4352-45fa-a3bc-fadcbb996325"
IDS = {
    "radiation": "sensor.ssm_radiation_level",
    "uv_index": "sensor.ssm_uv_index",
    "sun_time": "sensor.ssm_min_soltid",
}


def entry_for(hass, *, data=None, options=None, disabled=False, uid=LEGACY_ID):
    """Build the same config-entry schema as SSM 1.3.0."""
    return ConfigEntry(
        domain=DOMAIN,
        data=DATA if data is None else data,
        options=options or {},
        title="SSM",
        source="user",
        unique_id=uid,
        version=1,
        minor_version=1,
        discovery_keys={},
        subentries_data=(),
        pref_disable_new_entities=False,
        pref_disable_polling=False,
        disabled_by=ConfigEntryDisabler.USER if disabled else None,
    )


async def loaded(hass, **kwargs):
    """Set up an entry through Home Assistant."""
    entry = entry_for(hass, **kwargs)
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    return entry


async def test_setup_measurements_and_diagnostics(hass, clock, healthy_http):
    entry = await loaded(
        hass, data={**DATA, "secret": "omit-me", "latitude": 12.345678}
    )
    assert entry.state is ConfigEntryState.LOADED
    expected = {
        "radiation": ("132", "nSv/h"),
        "uv_index": ("5.04", None),
        "sun_time": ("30", "min"),
    }
    registry = er.async_get(hass)
    new_entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert len(new_entities) == 3
    assert {e.entity_id for e in new_entities} == set(IDS.values())
    for key, eid in IDS.items():
        state = hass.states.get(eid)
        assert state.state == expected[key][0]
        assert state.attributes.get("unit_of_measurement") == expected[key][1]
        assert state.attributes["state_class"] == "measurement"
        assert registry.async_get(eid).unique_id == f"{entry.entry_id}_{key}"
    assert (
        hass.states.get(IDS["radiation"]).attributes["last_updated"]
        == "2026-07-14T11:00:00+00:00"
    )
    uv = hass.states.get(IDS["uv_index"])
    assert uv.attributes["forecast_hour"] == "2026-07-14T11:00:00+00:00"
    assert uv.attributes["last_updated"] == "2026-07-14T05:36:08+00:00"
    assert uv.attributes["risk_level"] == "moderate"
    assert len(uv.attributes["hourly_forecast"]) == 24
    sun = hass.states.get(IDS["sun_time"])
    assert sun.attributes["calculation_method"] == "historical_location"
    assert sun.attributes["i_shade_direct_sun"] == 50
    assert sun.attributes["device_class"] == "duration"
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry_version"] == "1.1"
    assert diag["integration_version"] == "1.4.1"
    assert diag["radiation"]["observed_at"] == "2026-07-14T11:00:00+00:00"
    assert diag["sun_time"]["index_available"] is True
    payload = json.dumps(diag)
    for forbidden in (
        "omit-me",
        "12.345678",
        "stockholm",
        "latitude",
        LEGACY_ID,
        entry.entry_id,
    ):
        assert forbidden not in payload


async def test_legacy_registry_reload_and_resource_cleanup(hass, clock, healthy_http):
    entry = await loaded(hass, disabled=True, options={"station": 1})
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Old service",
    )
    devices.async_update_device(device.id, name_by_user="My services")
    registry = er.async_get(hass)
    before = {}
    for key, eid in IDS.items():
        old = registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{entry.entry_id}_{key}",
            config_entry=entry,
            device_id=device.id,
            suggested_object_id=eid.split(".")[-1],
        )
        before[eid] = registry.async_update_entity(
            old.entity_id,
            name=f"My {key}",
            disabled_by=er.RegistryEntryDisabler.USER if key == "uv_index" else None,
        )
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    session = async_get_clientsession(hass)
    for _ in range(2):
        coordinator = entry.runtime_data
        assert hass.states.get(IDS["radiation"]).state == "132"
        assert hass.states.get(IDS["uv_index"]) is None
        assert set(coordinator.async_contexts()) == {"radiation", "sun_time"}
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not list(coordinator.async_contexts())
        assert not session.closed
        assert hass.states.get(IDS["radiation"]).state == "unavailable"
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert devices.async_get(device.id).name_by_user == "My services"
    assert {
        e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    } == set(IDS.values())
    for eid, old in before.items():
        current = registry.async_get(eid)
        assert (
            current.id,
            current.device_id,
            current.unique_id,
            current.name,
            current.disabled_by,
        ) == (
            old.id,
            device.id,
            old.unique_id,
            old.name,
            er.RegistryEntryDisabler.USER if eid == IDS["uv_index"] else None,
        )
    assert (
        entry.version,
        entry.minor_version,
        entry.unique_id,
        entry.options["station"],
    ) == (1, 1, LEGACY_ID, 1)


async def test_outages_are_independent_and_recover(hass, clock, http, caplog):
    http.get(GAMMA, status=503)
    http.get(GAMMA, status=503)
    add_healthy_sources(http)
    entry = await loaded(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(IDS["radiation"]).state == "unavailable"
    assert hass.states.get(IDS["uv_index"]).state == "5.04"
    assert hass.states.get(IDS["sun_time"]).state == "30"
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["radiation"] == {
        "available": False,
        "error": "http_error",
        "observed_at": None,
    }
    clock.tick(timedelta(minutes=30))
    await entry.runtime_data.async_refresh()
    assert hass.states.get(IDS["radiation"]).state == "unavailable"
    assert caplog.text.count("SSM radiation unavailable") == 1
    clock.tick(timedelta(minutes=30))
    with caplog.at_level("INFO", logger="custom_components.ssm.coordinator"):
        await entry.runtime_data.async_refresh()
    assert hass.states.get(IDS["radiation"]).state == "132"
    assert "SSM radiation recovered" in caplog.text


@pytest.mark.parametrize(
    "data", [{}, {"station": "private/input", "location": "private/input"}]
)
async def test_invalid_stored_configuration(hass, clock, http, data):
    entry = await loaded(hass, data=data)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert not http.requests
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry_state"] == "setup_error"
    assert "private" not in json.dumps(diag)


async def test_initial_failure_retries_without_entities(hass, clock, http):
    http.get(GAMMA, status=500)
    entry = await loaded(hass, data={"station": "1"})
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert hass.states.get(IDS["radiation"]) is None
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["radiation"]["error"] == "http_error"
    assert diag["last_successful_poll"] is None
    http.get(GAMMA, payload=fixture("gamma"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(IDS["radiation"]).state == "132"


async def test_forecast_does_not_depend_on_radiation_or_sun_location(hass, clock, http):
    http.get(GAMMA, payload={"resolution": "Hour", "values": []})
    http.get(UV, payload=fixture("uv"))
    http.post(SUN_TIME_CALCULATE_URL, status=500)
    http.post(SUN_TIME_CALCULATE_WITH_INDEX_URL, payload=fixture("sun_index"))
    entry = await loaded(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(IDS["radiation"]).state == "unavailable"
    assert hass.states.get(IDS["sun_time"]).state == "50"
    assert (
        hass.states.get(IDS["sun_time"]).attributes["calculation_method"]
        == "forecast_uv_index"
    )


async def test_location_independent_of_missing_uv_and_qualitative(hass, clock, http):
    http.get(UV, payload={"response": None})
    http.post(SUN_TIME_CALCULATE_URL, payload=fixture("sun_winter"))
    entry = await loaded(hass, data={k: v for k, v in DATA.items() if k != "station"})
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(IDS["uv_index"]).state == "unavailable"
    state = hass.states.get(IDS["sun_time"])
    assert state.state == "unknown"
    assert state.attributes["rest_of_day"] is True
    assert state.attributes["shade_direct_sun"] is None


async def test_poll_cadence_reuses_success_and_preserves_freshness(
    hass, clock, healthy_http
):
    entry = await loaded(hass)

    def requests():
        return sum(len(x) for x in healthy_http.requests.values())

    assert requests() == 4
    before = hass.states.get(IDS["uv_index"])
    clock.tick(timedelta(minutes=15))
    await entry.runtime_data.async_refresh()
    assert requests() == 4
    assert hass.states.get(IDS["uv_index"]) is before
    clock.tick(timedelta(minutes=15))
    await entry.runtime_data.async_refresh()
    assert requests() == 5
    clock.tick(timedelta(minutes=30))
    await entry.runtime_data.async_refresh()
    assert requests() == 8
    after = hass.states.get(IDS["uv_index"])
    assert after.state == "4.42"
    assert after.attributes["last_updated"] == before.attributes["last_updated"]
    assert after.attributes["forecast_hour"] == "2026-07-14T12:00:00+00:00"


async def test_uv_only_recovers_after_missing_hour(hass, clock, http):
    forecast = fixture("uv")
    forecast["response"]["location"]["name"] = "Sverige (Abisko)"
    current_day = forecast["response"]["location"]["date"][1]
    current_day["hourlyUvIndex"] = [0] * 25
    current_day["maxUvIndex"] = None
    gap = fixture("uv")
    gap["response"]["location"]["name"] = "Sverige (Abisko)"
    gap["response"]["location"]["date"][1]["hourlyUvIndex"][13] = None
    http.get(UV, payload=gap)
    http.post(SUN_TIME_CALCULATE_WITH_INDEX_URL, status=500)
    http.get(UV, payload=forecast, repeat=True)
    http.post(SUN_TIME_CALCULATE_WITH_INDEX_URL, payload=fixture("sun_index"))
    http.get(GAMMA, payload=fixture("gamma"), repeat=True)
    entry = await loaded(hass, data={**DATA, "location": "sverige-abisko"})
    assert hass.states.get(IDS["uv_index"]).state == "unavailable"
    assert hass.states.get(IDS["sun_time"]).state == "unavailable"
    clock.tick(timedelta(minutes=15))
    await entry.runtime_data.async_refresh()
    assert hass.states.get(IDS["uv_index"]).state == "0.0"
    assert hass.states.get(IDS["uv_index"]).attributes["risk_level"] is None
    clock.tick(timedelta(minutes=15))
    await entry.runtime_data.async_refresh()
    assert hass.states.get(IDS["sun_time"]).state == "50"
    index_payload = next(
        calls for (method, _), calls in http.requests.items() if method == "POST"
    )
    assert [params["json"]["uvIndex"] for _, params in index_payload] == [0, 0]


@pytest.mark.parametrize(
    ("data", "source", "category"),
    [
        ({**DATA, "station": "not-a-station"}, "radiation", "invalid_station"),
        ({**DATA, "location": "not-a-location"}, "uv", "invalid_location"),
        ({**DATA, "skin_type": "9"}, "sun_time", None),
    ],
)
async def test_invalid_legacy_choice_does_not_block_others(
    hass, clock, healthy_http, data, source, category
):
    entry = await loaded(hass, data=data)
    assert entry.state is ConfigEntryState.LOADED
    diag = await async_get_config_entry_diagnostics(hass, entry)
    if category is not None:
        assert diag[source]["error"] == category
    else:
        assert diag[source]["location_available"] is False
        assert diag[source]["index_available"] is False
