"""Buttons for the Emby Library integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import EmbyClient, EmbyError, ServerInfo
from .const import DOMAIN
from .coordinator import EmbyConfigEntry, ServerCoordinator
from .entity import server_device_info

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class EmbyButtonDescription(ButtonEntityDescription):
    """Describe an Emby button."""

    press_fn: Callable[[EmbyClient], Awaitable[None]]
    error_key: str
    supported_fn: Callable[[ServerInfo], bool] = lambda server: True


BUTTONS = (
    EmbyButtonDescription(
        key="scan_library",
        translation_key="scan_library",
        icon="mdi:folder-refresh",
        press_fn=lambda client: client.scan_library(),
        error_key="scan_failed",
    ),
    EmbyButtonDescription(
        key="restart",
        translation_key="restart",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.restart(),
        error_key="restart_failed",
        # Only an explicit "no" from the server rules a restart out
        supported_fn=lambda server: server.can_restart is not False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EmbyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    async_add_entities(EmbyButton(entry, description) for description in BUTTONS)


class EmbyButton(CoordinatorEntity[ServerCoordinator], ButtonEntity):
    """An action on an Emby server."""

    _attr_has_entity_name = True
    entity_description: EmbyButtonDescription

    def __init__(
        self, entry: EmbyConfigEntry, description: EmbyButtonDescription
    ) -> None:
        """Initialize the button."""
        super().__init__(entry.runtime_data.server)
        self.entity_description = description
        self._attr_unique_id = f"{self.coordinator.data.id}_{description.key}"
        self._attr_device_info = server_device_info(entry)

    @property
    def available(self) -> bool:
        """Return whether the server is online and supports the action."""
        return super().available and self.entity_description.supported_fn(
            self.coordinator.data
        )

    async def async_press(self) -> None:
        """Run the action."""
        try:
            await self.entity_description.press_fn(self.coordinator.client)
        except EmbyError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=self.entity_description.error_key,
                translation_placeholders={"error": str(err)},
            ) from err
