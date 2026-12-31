"""Buttons for the Emby Library integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import EmbyError
from .const import DOMAIN
from .coordinator import EmbyConfigEntry
from .entity import server_device_info

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EmbyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    async_add_entities([ScanLibraryButton(entry)])


class ScanLibraryButton(ButtonEntity):
    """Start a scan of all Emby libraries."""

    _attr_has_entity_name = True
    _attr_translation_key = "scan_library"
    _attr_icon = "mdi:folder-refresh"

    def __init__(self, entry: EmbyConfigEntry) -> None:
        """Initialize the button."""
        self._client = entry.runtime_data.client
        self._attr_unique_id = f"{entry.runtime_data.server.id}_scan_library"
        self._attr_device_info = server_device_info(entry)

    async def async_press(self) -> None:
        """Start the scan."""
        try:
            await self._client.scan_library()
        except EmbyError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="scan_failed",
                translation_placeholders={"error": str(err)},
            ) from err
