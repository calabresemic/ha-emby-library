"""Test setup, entities and unloading."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.api import EmbyAuthError, EmbyError, ServerInfo


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_entities_and_unload(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    for entity, state in {
        "movies": "12",
        "tv_series": "3",
        "songs": "unknown",  # Missing from the response, so not reported as zero
        "active_streams": "2",
        "transcoding_streams": "1",
        "latest_movie": "Newest (2026)",
        "latest_episode": "Show S01E02: Pilot",
    }.items():
        assert hass.states.get(f"sensor.test_emby_{entity}").state == state
    # Disabled by default, the album because there are none
    for entity in ("books", "latest_album"):
        entity_id = f"sensor.test_emby_{entity}"
        assert hass.states.get(entity_id) is None
        registry_entry = er.async_get(hass).async_get(entity_id)
        assert registry_entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    assert hass.states.get("sensor.test_emby_latest_movie").attributes["items"] == [
        {"title": "Newest (2026)", "added": "2026-12-31T10:00:00Z"},
        {"title": "Older", "added": None},
    ]
    assert "items" not in hass.states.get("sensor.test_emby_movies").attributes

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize(
    ("button", "method"),
    [("scan_library", "scan_library"), ("restart_server", "restart")],
)
async def test_buttons(
    hass: HomeAssistant,
    client: AsyncMock,
    config_entry: MockConfigEntry,
    button: str,
    method: str,
) -> None:
    await _setup(hass, config_entry)
    call = ("button", "press", {"entity_id": f"button.test_emby_{button}"})
    getattr(client, method).assert_not_awaited()

    await hass.services.async_call(*call, blocking=True)
    getattr(client, method).assert_awaited_once()

    getattr(client, method).side_effect = EmbyError("offline")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(*call, blocking=True)


async def test_server_status(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    assert hass.states.get("binary_sensor.test_emby_update_available").state == "on"
    assert hass.states.get("binary_sensor.test_emby_restart_pending").state == "off"

    client.get_server_info.return_value = ServerInfo(
        "server-1", "Test Emby", "4.9.1.0", restart_pending=True, can_restart=False
    )
    await config_entry.runtime_data.server.async_refresh()
    await hass.async_block_till_done()

    states = hass.states
    assert states.get("binary_sensor.test_emby_update_available").state == "unknown"
    assert states.get("binary_sensor.test_emby_restart_pending").state == "on"
    assert states.get("button.test_emby_restart_server").state == "unavailable"
    assert states.get("button.test_emby_scan_library").state != "unavailable"
    devices = dr.async_entries_for_config_entry(
        dr.async_get(hass), config_entry.entry_id
    )
    assert [device.sw_version for device in devices] == ["4.9.1.0"]


@pytest.mark.parametrize(
    ("error", "state", "reauth_flows"),
    [
        (EmbyError(), ConfigEntryState.SETUP_RETRY, 0),
        (EmbyAuthError(), ConfigEntryState.SETUP_ERROR, 1),
    ],
)
async def test_setup_failure(
    hass: HomeAssistant,
    client: AsyncMock,
    config_entry: MockConfigEntry,
    error: EmbyError,
    state: ConfigEntryState,
    reauth_flows: int,
) -> None:
    client.get_server_info.side_effect = error
    await _setup(hass, config_entry)
    assert config_entry.state is state
    assert len(hass.config_entries.flow.async_progress()) == reauth_flows
