"""Start an isolated real Home Assistant with public SSM data and SQLite."""

from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.tasks import StatisticsTask, SynchronizeTask
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import async_initialize_recorder
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .validate_live import require

_ENTITIES = {
    "sensor.ssm_radiation_level": ("radiation", "nSv/h"),
    "sensor.ssm_uv_index": ("uv_index", None),
    "sensor.ssm_min_soltid": ("sun_time", "min"),
}


def statistics(directory: Path) -> dict[str, tuple[int, str | None, int, float]]:
    """Read only the temporary Recorder database."""
    with sqlite3.connect(directory / "home-assistant_v2.db") as connection:
        return {
            entity: (metadata_id, unit, statistic_count, first_mean)
            for entity, metadata_id, unit, statistic_count, first_mean in connection.execute(
                """SELECT meta.statistic_id, meta.id, meta.unit_of_measurement, count(term.id),
                          (SELECT first.mean FROM statistics_short_term AS first
                           WHERE first.metadata_id = meta.id ORDER BY first.start_ts LIMIT 1)
                FROM statistics_meta AS meta
                JOIN statistics_short_term AS term ON term.metadata_id = meta.id
                GROUP BY meta.statistic_id, meta.id, meta.unit_of_measurement"""
            )
            if entity in _ENTITIES
        }


async def compile_statistics(
    hass: HomeAssistant, directory: Path, start: datetime
) -> dict[str, tuple[int, str | None, int, float]]:
    """Compile and commit a five-minute slot in the isolated recorder."""
    recorder = get_instance(hass)
    await recorder.async_block_till_done()
    recorder.queue_task(StatisticsTask(start, False))
    committed: asyncio.Future[None] = hass.loop.create_future()
    recorder.queue_task(SynchronizeTask(committed))
    await asyncio.wait_for(committed, timeout=10)
    return await hass.async_add_executor_job(statistics, directory)


async def smoke(directory: Path) -> None:
    """Load, reload and unload a representative 1.3.0 entry on live sources."""
    config = HomeAssistant(str(directory))
    config.config.skip_pip = True
    loader.async_setup(config)
    config.config_entries = ConfigEntries(config, {})
    try:
        require(await async_load_base_functionality(config), "Core bootstrap failed.")
        require(
            await async_setup_component(config, "network", {}), "Network setup failed."
        )
        async_initialize_recorder(config)
        require(
            await async_setup_component(config, "recorder", {"recorder": {}}),
            "SQLite recorder setup failed.",
        )
        await config.async_start()
        require(
            await async_setup_component(config, "sensor", {}), "Sensor setup failed."
        )
        # Seed the original state classes and units into real Recorder statistics.
        now = dt_util.utcnow()
        initial_slot = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)
        for entity, (_, unit) in _ENTITIES.items():
            attributes = {"state_class": "measurement"}
            if unit is not None:
                attributes["unit_of_measurement"] = unit
            config.states.async_set(entity, "1", attributes)
        original = await compile_statistics(config, directory, initial_slot)
        require(
            set(original) == set(_ENTITIES), "Legacy statistics could not be seeded."
        )
        for entity in _ENTITIES:
            config.states.async_remove(entity)

        entry = ConfigEntry(
            domain="ssm",
            data={
                "name": "SSM",
                "station": "1",
                "location": "sverige-stockholm",
                "skin_type": "2",
            },
            options={},
            title="SSM",
            source="user",
            unique_id="458f3da8-7156-48d0-aaf0-46d559ddbf6d",
            version=1,
            minor_version=1,
            discovery_keys=MappingProxyType({}),
            subentries_data=(),
            pref_disable_new_entities=False,
            pref_disable_polling=False,
            disabled_by=None,
        )
        await config.config_entries.async_add(entry)
        await config.async_block_till_done()
        require(entry.state is ConfigEntryState.LOADED, "SSM did not load.")
        registry = er.async_get(config)
        before = {}
        for entity, (suffix, unit) in _ENTITIES.items():
            state, registered = config.states.get(entity), registry.async_get(entity)
            if state is None or registered is None or registered.device_id is None:
                raise ValueError(f"{entity} has no live state or device association.")
            require(
                state.state not in ("unknown", "unavailable")
                or (
                    suffix == "sun_time" and state.attributes.get("rest_of_day") is True
                ),
                f"{entity}: {state.state}",
            )
            require(
                state.attributes.get("unit_of_measurement") == unit,
                f"{entity} unit changed.",
            )
            require(
                state.attributes.get("state_class") == "measurement",
                f"{entity} state class changed.",
            )
            require(
                registered.unique_id == f"{entry.entry_id}_{suffix}",
                f"{entity} unique ID changed.",
            )
            require(
                dr.async_get(config).async_get(registered.device_id) is not None,
                f"{entity} device not found.",
            )
            before[entity] = registered.id, registered.device_id
            print(
                f"PASS {entity}={state.state} {unit or '(unitless)'} "
                f"source time {state.attributes.get('last_updated')}"
            )

        metadata = await compile_statistics(
            config, directory, initial_slot + timedelta(minutes=5)
        )
        for entity, (_, unit) in _ENTITIES.items():
            state = config.states.get(entity)
            metadata_id, current_unit, sample_count, original_mean = metadata[entity]
            require(
                metadata_id == original[entity][0]
                and current_unit == unit
                and original_mean == 1,
                f"SQLite statistics identity, unit or existing sample changed for {entity}.",
            )
            if state is not None and state.state != "unknown":
                require(
                    sample_count > original[entity][2],
                    f"No new valid statistic for {entity}.",
                )
        print(f"PASS SQLite short-term statistics for {', '.join(metadata)}")

        require(
            await config.config_entries.async_reload(entry.entry_id),
            "SSM reload failed.",
        )
        await config.async_block_till_done()
        for entity, ids in before.items():
            updated = registry.async_get(entity)
            require(
                updated is not None and (updated.id, updated.device_id) == ids,
                f"{entity} registry association changed on reload.",
            )
        require(
            set(before)
            == {
                e.entity_id
                for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            },
            "Unexpected or duplicate SSM entities.",
        )
        require(
            await config.config_entries.async_unload(entry.entry_id),
            "SSM unloading failed.",
        )
        require(
            await config.async_add_executor_job(statistics, directory) == metadata,
            "Recorded statistics changed when the entry was reloaded.",
        )
        print("PASS reload, registry identity, statistics persistence and unload")
    finally:
        await config.async_stop(force=True)


def main() -> None:
    """Run from a fresh configuration directory with no production inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Allow requests to the public SSM services."
    )
    if not parser.parse_args().live:
        parser.error("Pass --live to perform the public requests.")
    logging.basicConfig(level=logging.WARNING)
    with TemporaryDirectory(prefix="ssm-ha-smoke-") as temp:
        directory = Path(temp)
        shutil.copytree(
            Path(__file__).parents[1] / "custom_components" / "ssm",
            directory / "custom_components" / "ssm",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        asyncio.run(smoke(directory), debug=True)


if __name__ == "__main__":
    main()
