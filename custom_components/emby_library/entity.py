"""Shared entity helpers for the Emby Library integration."""

from __future__ import annotations

from homeassistant.const import CONF_URL
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN
from .coordinator import EmbyConfigEntry


def server_device_info(entry: EmbyConfigEntry) -> DeviceInfo:
    """Describe the Emby server as a device."""
    server = entry.runtime_data.server.data
    return DeviceInfo(
        identifiers={(DOMAIN, server.id)},
        entry_type=DeviceEntryType.SERVICE,
        manufacturer="Emby",
        model="Emby Server",
        name=server.name,
        sw_version=server.version,
        configuration_url=entry.data[CONF_URL],
    )
