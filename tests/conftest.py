"""Deterministic SSM fixtures at the Home Assistant HTTP boundary."""

import json
import re
import shutil
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, ThreadedResolver
from freezegun import freeze_time
from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from yarl import URL

from custom_components.ssm.const import (
    RADIATION_HISTORY_URL,
    RADIATION_STATIONS_URL,
    SUN_TIME_CALCULATE_URL,
    SUN_TIME_CALCULATE_WITH_INDEX_URL,
)

NOW = datetime.fromisoformat("2026-07-14T11:10:00+00:00")
GAMMA = re.compile(re.escape(RADIATION_HISTORY_URL) + r"\?")
UV = re.compile(r"https://www\.stralsakerhetsmyndigheten\.se/api/uvindex/[^?]+\?")
FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name):
    """Load a fresh copy of the sanitized public example."""
    return json.loads((FIXTURES / f"{name}.json").read_bytes())


@pytest.fixture
async def hass(tmp_path, monkeypatch):
    """Boot real Core in a temporary directory, using the installed HA version."""
    shutil.copytree(
        Path(__file__).parents[1] / "custom_components" / "ssm",
        tmp_path / "custom_components" / "ssm",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    instance = HomeAssistant(str(tmp_path))
    instance.config.skip_pip = True
    loader.async_setup(instance)
    instance.config_entries = ConfigEntries(instance, {})

    # Core's default mDNS resolver would open sockets before any HTTP request.
    def resolver(*args):
        result = ThreadedResolver()
        result.real_close = result.close
        return result

    monkeypatch.setattr(
        "homeassistant.helpers.aiohttp_client._async_make_resolver", resolver
    )
    try:
        assert await async_load_base_functionality(instance)
        await instance.async_start()
        yield instance
    finally:
        await instance.async_stop(force=True)


@pytest.fixture
def clock(monkeypatch):
    """Freeze the sensor clock and make it adjustable within a test."""
    with freeze_time(NOW, real_asyncio=True) as freezer:
        monkeypatch.setattr(
            "homeassistant.util.dt.utcnow",
            lambda: NOW + (freezer() - NOW.replace(tzinfo=None)),
        )
        yield freezer


class MockHTTP:
    """Mock aiohttp at the session request boundary with an async response stream."""

    def __init__(self):
        self.routes = []
        self.requests = defaultdict(list)

    def get(self, match, **response):
        self.routes.append(("GET", match, response))

    def post(self, match, **response):
        self.routes.append(("POST", match, response))

    @asynccontextmanager
    async def request(self, method, url, **kwargs):
        url = URL(url).extend_query(kwargs["params"] or {})
        self.requests[(method, url)].append((url, kwargs))
        for index, (candidate, match, result) in enumerate(self.routes):
            if candidate != method or not (
                str(url) == match if isinstance(match, str) else match.search(str(url))
            ):
                continue
            if not result.get("repeat"):
                self.routes.pop(index)
            if error := result.get("exception"):
                raise error
            body = result.get("body", json.dumps(result.get("payload"))).encode()

            async def chunks(size, body=body):
                for position in range(0, len(body), size):
                    yield body[position : position + size]

            yield SimpleNamespace(
                status=result.get("status", 200),
                headers=result.get("headers", {}),
                content=SimpleNamespace(iter_chunked=chunks),
            )
            return
        raise AssertionError(f"Unexpected HTTP request {method} {url}")


@pytest.fixture
def http(monkeypatch):
    """Use deterministic async HTTP responses with no network access."""
    mock = MockHTTP()
    monkeypatch.setattr(
        ClientSession,
        "request",
        lambda _, *args, **kwargs: mock.request(*args, **kwargs),
    )
    return mock


@pytest.fixture
def healthy_http(http):
    """Serve all configured sources for a synthetic public location."""
    add_healthy_sources(http)
    return http


def add_healthy_sources(http):
    """Register validated gamma, forecast and calculator responses."""
    http.get(GAMMA, payload=fixture("gamma"), repeat=True)
    http.get(UV, payload=fixture("uv"), repeat=True)
    http.post(SUN_TIME_CALCULATE_URL, payload=fixture("sun_location"), repeat=True)
    http.post(
        SUN_TIME_CALCULATE_WITH_INDEX_URL, payload=fixture("sun_index"), repeat=True
    )
    http.get(RADIATION_STATIONS_URL, payload=fixture("stations"), repeat=True)
