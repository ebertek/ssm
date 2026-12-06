"""Test setup and in-place reconfiguration through Home Assistant."""

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ssm.config_flow import SSMConfigFlow
from custom_components.ssm.const import DOMAIN

from .conftest import GAMMA, UV, fixture
from .test_integration import DATA, IDS, LEGACY_ID, entry_for, loaded


async def start(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return result["flow_id"]


async def reconfigure(hass, entry):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )


async def test_create_and_duplicate(hass, clock, healthy_http):
    result = await hass.config_entries.flow.async_configure(await start(hass), DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.title == "SSM"
    assert entry.unique_id == "ssm:1:sverige-stockholm"
    assert hass.states.get(IDS["radiation"]).state == "132"
    repeat = await hass.config_entries.flow.async_configure(
        await start(hass), {**DATA, "skin_type": "3", "name": "Other"}
    )
    assert repeat["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({}, {"base": "select_source"}),
        ({"station": "strange"}, {"station": "invalid_station"}),
        ({"station": "20"}, {"station": "invalid_station"}),
        ({"location": "nonexistent"}, {"location": "invalid_location"}),
        ({"station": "1", "skin_type": "2"}, {"skin_type": "invalid_skin_type"}),
    ],
)
async def test_invalid_inputs(hass, clock, http, data, errors):
    flow = SSMConfigFlow()
    flow.hass = hass
    result = await flow.async_step_user({"name": "SSM", **data})
    assert result["errors"] == errors
    assert not http.requests


@pytest.mark.parametrize(
    ("station", "error"),
    [(True, {"station": "station_no_data"}), (False, {"location": "cannot_connect"})],
)
async def test_upstream_validation_and_retry(hass, clock, http, station, error):
    if station:
        http.get(GAMMA, payload={"resolution": "Hour", "values": []})
        http.get(GAMMA, payload=fixture("gamma"), repeat=True)
        data = {"station": "1"}
    else:
        http.get(UV, status=503)
        http.get(UV, payload=fixture("uv"), repeat=True)
        data = {"location": "sverige-stockholm"}
    flow_id = await start(hass)
    attempted = await hass.config_entries.flow.async_configure(flow_id, data)
    assert attempted["errors"] == error
    done = await hass.config_entries.flow.async_configure(flow_id, data)
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_station_connection_failure(hass, clock, http):
    http.get(GAMMA, status=500)
    result = await hass.config_entries.flow.async_configure(
        await start(hass), {"station": "1"}
    )
    assert result["errors"] == {"station": "cannot_connect"}


async def test_reconfigure_legacy_options_and_remove_source(hass, clock, healthy_http):
    entry = await loaded(hass, options={"station": "4", "old_preference": "retained"})
    flow = await reconfigure(hass, entry)
    assert flow["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"station": "1279", "location": "none", "skin_type": "none"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.unique_id == LEGACY_ID
    assert entry.data == {"name": "SSM", "station": "1279"}
    assert entry.options == {"old_preference": "retained"}
    assert hass.states.get(IDS["radiation"]).state == "132"
    assert hass.states.get(IDS["uv_index"]).state == "unavailable"


async def test_modern_reconfigure_duplicate_and_unique_id(hass, clock, healthy_http):
    one = await loaded(hass, data={"name": "SSM", "station": "1"}, uid="ssm:1:-")
    other = await loaded(
        hass, data={"name": "Elsewhere", "station": "2"}, uid="ssm:2:-"
    )
    flow = await reconfigure(hass, other)
    repeat = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"station": "1"}
    )
    assert repeat["reason"] == "already_configured"
    assert other.unique_id == "ssm:2:-"
    flow = await reconfigure(hass, other)
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"station": "5"}
    )
    assert done["reason"] == "reconfigure_successful"
    assert other.unique_id == "ssm:5:-"
    assert one.unique_id == "ssm:1:-"
    await hass.async_block_till_done()


async def test_prevent_duplicate_against_unloaded_legacy_entry(hass, clock, http):
    legacy = entry_for(hass, disabled=True)
    await hass.config_entries.async_add(legacy)
    result = await hass.config_entries.flow.async_configure(await start(hass), DATA)
    assert result["reason"] == "already_configured"
    assert not http.requests


async def test_reconfigure_duplicate_appearing_during_validation(
    hass, clock, healthy_http, monkeypatch
):
    """The settings can become a duplicate while an upstream request is pending."""
    from asyncio import Event, create_task

    entry = await loaded(hass, data={"station": "1"}, uid="ssm:1:-")
    entered, resume = Event(), Event()
    validate = SSMConfigFlow._validate

    async def delayed(self, settings, previous):
        entered.set()
        await resume.wait()
        return await validate(self, settings, previous)

    monkeypatch.setattr(SSMConfigFlow, "_validate", delayed)
    flow = await reconfigure(hass, entry)
    task = create_task(
        hass.config_entries.flow.async_configure(flow["flow_id"], {"station": "2"})
    )
    await entered.wait()
    await loaded(hass, data={"station": "2"}, uid="legacy-entry-id")
    resume.set()
    assert (await task)["reason"] == "already_configured"
    assert entry.data == {"station": "1"}
