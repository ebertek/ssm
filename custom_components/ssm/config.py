"""Read current and legacy SSM config entries without rewriting stored data."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from homeassistant.const import CONF_NAME

from .const import CONF_LOCATION, CONF_SKIN_TYPE, CONF_STATION, DEFAULT_NAME

NO_SELECTION: Final = "none"
SOURCE_KEYS: Final = (CONF_STATION, CONF_LOCATION, CONF_SKIN_TYPE)


@dataclass(frozen=True, slots=True)
class Settings:
    """Effective selections, including values from legacy options flows."""

    name: str
    station: str | None
    location: str | None
    skin_type: str | None

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> Settings:
        """Read stored selector values, including legacy numeric IDs."""

        def selection(key: str) -> str | None:
            value = data.get(key)
            if type(value) is int:
                return str(value)
            if isinstance(value, str) and value not in ("", NO_SELECTION):
                return value
            return None

        name = data.get(CONF_NAME)
        return cls(
            name if isinstance(name, str) and name else DEFAULT_NAME,
            selection(CONF_STATION),
            selection(CONF_LOCATION),
            selection(CONF_SKIN_TYPE),
        )

    @property
    def identity(self) -> str:
        """Identify a station and forecast pair independently of preferences."""
        return f"ssm:{self.station or '-'}:{self.location or '-'}"
