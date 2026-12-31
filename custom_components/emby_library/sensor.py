"""Sensors for the Emby Library integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import EmbyConfigEntry, EmbyCoordinator
from .entity import server_device_info

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EmbySensorDescription(SensorEntityDescription):
    """Describe an Emby sensor."""

    value_fn: Callable[[Any], int | None]


def _count(
    key: str, api_field: str, icon: str, enabled: bool = True
) -> EmbySensorDescription:
    """Describe a sensor for one field of Emby's item counts."""
    return EmbySensorDescription(
        key=key,
        translation_key=key,
        icon=icon,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=enabled,
        value_fn=lambda counts: counts.get(api_field),
    )


def _is_transcoding(session: dict[str, Any]) -> bool:
    return (session.get("PlayState") or {}).get("PlayMethod") == "Transcode"


LIBRARY_SENSORS = (
    _count("movies", "MovieCount", "mdi:movie"),
    _count("series", "SeriesCount", "mdi:television-classic"),
    _count("episodes", "EpisodeCount", "mdi:television-play"),
    _count("albums", "AlbumCount", "mdi:album"),
    _count("songs", "SongCount", "mdi:music-note"),
    _count("artists", "ArtistCount", "mdi:account-music", enabled=False),
    _count("music_videos", "MusicVideoCount", "mdi:video", enabled=False),
    _count("collections", "BoxSetCount", "mdi:folder-multiple", enabled=False),
    _count("books", "BookCount", "mdi:book", enabled=False),
)

SESSION_SENSORS = (
    EmbySensorDescription(
        key="active_streams",
        translation_key="active_streams",
        icon="mdi:play-network",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=len,
    ),
    EmbySensorDescription(
        key="transcoding_streams",
        translation_key="transcoding_streams",
        icon="mdi:cog-play",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda sessions: sum(map(_is_transcoding, sessions)),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EmbyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    data = entry.runtime_data
    async_add_entities(
        EmbySensor(entry, coordinator, description)
        for coordinator, descriptions in (
            (data.library, LIBRARY_SENSORS),
            (data.sessions, SESSION_SENSORS),
        )
        for description in descriptions
    )


class EmbySensor(CoordinatorEntity[EmbyCoordinator], SensorEntity):
    """A number reported by an Emby server."""

    _attr_has_entity_name = True
    entity_description: EmbySensorDescription

    def __init__(
        self,
        entry: EmbyConfigEntry,
        coordinator: EmbyCoordinator,
        description: EmbySensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.runtime_data.server.data.id}_{description.key}"
        self._attr_device_info = server_device_info(entry)

    @property
    def native_value(self) -> int | None:
        """Return the current value."""
        return self.entity_description.value_fn(self.coordinator.data)
