"""Binary sensors for the Emby Library integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ServerInfo
from .coordinator import EmbyConfigEntry, ServerCoordinator
from .entity import server_device_info

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EmbyBinarySensorDescription(BinarySensorEntityDescription):
    """Describe an Emby binary sensor."""

    value_fn: Callable[[ServerInfo], bool | None]


BINARY_SENSORS = (
    EmbyBinarySensorDescription(
        key="update_available",
        translation_key="update_available",
        device_class=BinarySensorDeviceClass.UPDATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda server: server.update_available,
    ),
    EmbyBinarySensorDescription(
        key="restart_pending",
        translation_key="restart_pending",
        icon="mdi:restart-alert",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda server: server.restart_pending,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EmbyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_entities(
        EmbyBinarySensor(entry, description) for description in BINARY_SENSORS
    )


class EmbyBinarySensor(CoordinatorEntity[ServerCoordinator], BinarySensorEntity):
    """A yes/no status reported by an Emby server."""

    _attr_has_entity_name = True
    entity_description: EmbyBinarySensorDescription

    def __init__(
        self, entry: EmbyConfigEntry, description: EmbyBinarySensorDescription
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(entry.runtime_data.server)
        self.entity_description = description
        self._attr_unique_id = f"{self.coordinator.data.id}_{description.key}"
        self._attr_device_info = server_device_info(entry)

    @property
    def is_on(self) -> bool | None:
        """Return the current status, or None if the server does not report it."""
        return self.entity_description.value_fn(self.coordinator.data)
