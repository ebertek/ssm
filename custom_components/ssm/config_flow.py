"""Configure stations, forecasts, and optional sun-exposure estimates."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.util import dt as dt_util

from .api import SSMClient, SSMError
from .config import NO_SELECTION, SOURCE_KEYS, Settings
from .const import (
    CONF_LOCATION,
    CONF_SKIN_TYPE,
    CONF_STATION,
    DEFAULT_NAME,
    DOMAIN,
    LOCATION_BY_ID,
    LOCATIONS,
    REPLACEMENT_STATIONS,
    SKIN_TYPE_IDS,
    SKIN_TYPES,
    STATION_BY_ID,
    STATIONS,
)

# Core 2026.12 aliases legacy imports to Probatio at runtime. Use its types
# for strict checks while keeping the older supported releases importable.
if TYPE_CHECKING:
    import probatio as vol
else:
    import voluptuous as vol


def _select(key: str, choices: list[str]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[NO_SELECTION, *choices],
            translation_key=key,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


def _schema(*, configure_name: bool) -> vol.Schema:
    fields: dict[vol.Required, object] = {}
    if configure_name:
        fields[vol.Required(CONF_NAME, default=DEFAULT_NAME)] = vol.All(
            str, vol.Strip, vol.Length(min=1, max=100)
        )
    station_options: list[SelectOptionDict] = [
        {"value": NO_SELECTION, "label": "None"},
        *[
            SelectOptionDict(value=station["id"], label=station["name"])
            for station in STATIONS
        ],
    ]
    fields[vol.Required(CONF_STATION, default=NO_SELECTION)] = SelectSelector(
        SelectSelectorConfig(
            options=station_options,
            translation_key=CONF_STATION,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )
    fields[vol.Required(CONF_LOCATION, default=NO_SELECTION)] = _select(
        CONF_LOCATION, [location["id"] for location in LOCATIONS]
    )
    fields[vol.Required(CONF_SKIN_TYPE, default=NO_SELECTION)] = _select(
        CONF_SKIN_TYPE, [skin_type["id"] for skin_type in SKIN_TYPES]
    )
    return vol.Schema(fields)


def _source_data(settings: Settings) -> dict[str, str]:
    return {
        key: value
        for key, value in zip(
            SOURCE_KEYS,
            (settings.station, settings.location, settings.skin_type),
            strict=True,
        )
        if value is not None
    }


class SSMConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up an SSM service or reconfigure an existing entry in place."""

    VERSION = 1
    MINOR_VERSION = 1

    async def _validate(
        self, settings: Settings, previous: Settings | None
    ) -> dict[str, str]:
        if not settings.station and not settings.location:
            return {"base": "select_source"}
        if settings.station and (
            settings.station not in STATION_BY_ID
            or (
                settings.station in REPLACEMENT_STATIONS
                and (previous is None or previous.station != settings.station)
            )
        ):
            return {CONF_STATION: "invalid_station"}
        location = LOCATION_BY_ID.get(settings.location or "")
        if settings.location and location is None:
            return {CONF_LOCATION: "invalid_location"}
        if settings.skin_type and (
            settings.skin_type not in SKIN_TYPE_IDS or location is None
        ):
            return {CONF_SKIN_TYPE: "invalid_skin_type"}

        client = SSMClient(async_get_clientsession(self.hass))
        now = dt_util.utcnow()
        if settings.station and (
            previous is None or previous.station != settings.station
        ):
            try:
                await client.radiation(settings.station, now)
            except SSMError as err:
                return {
                    CONF_STATION: "station_no_data"
                    if err.category == "no_recent_observation"
                    else "cannot_connect"
                }
        if location and (previous is None or previous.location != settings.location):
            try:
                forecast = await client.uv(location["api_name"], now)
                forecast.current(now)
            except SSMError:
                return {CONF_LOCATION: "cannot_connect"}
        return {}

    def _duplicate(self, settings: Settings, current: ConfigEntry | None) -> bool:
        return any(
            entry is not current
            and Settings.from_mapping(entry.data | entry.options).identity
            == settings.identity
            for entry in self._async_current_entries(include_ignore=False)
        )

    async def _step(
        self,
        step: str,
        user_input: Mapping[str, Any] | None,
        entry: ConfigEntry | None = None,
    ) -> ConfigFlowResult:
        previous = Settings.from_mapping(entry.data | entry.options) if entry else None
        suggestions = _source_data(previous) if previous else {}
        errors: dict[str, str] = {}
        if user_input is not None:
            settings = Settings.from_mapping(user_input)
            if self._duplicate(settings, entry):
                return self.async_abort(reason="already_configured")
            errors = await self._validate(settings, previous)
            if not errors:
                if entry is None:
                    await self.async_set_unique_id(settings.identity)
                    self._abort_if_unique_id_configured()
                if self._duplicate(settings, entry):
                    return self.async_abort(reason="already_configured")
                sources = _source_data(settings)
                if entry is None:
                    return self.async_create_entry(
                        title=settings.name, data={CONF_NAME: settings.name, **sources}
                    )
                data = {
                    key: value
                    for key, value in entry.data.items()
                    if key not in SOURCE_KEYS
                }
                options = {
                    key: value
                    for key, value in entry.options.items()
                    if key not in SOURCE_KEYS
                }
                # Legacy entry UUIDs are retained. Modern identities follow the source pair.
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=settings.identity
                    if (entry.unique_id or "").startswith("ssm:")
                    else entry.unique_id,
                    data={**data, **sources},
                    options=options,
                    reload_even_if_entry_is_unchanged=False,
                )
            suggestions = dict(user_input)
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                _schema(configure_name=entry is None), suggestions
            ),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle UI installation."""
        return await self._step("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace source choices while retaining the existing entry and registries."""
        return await self._step(
            "reconfigure", user_input, self._get_reconfigure_entry()
        )
