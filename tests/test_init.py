"""Test setup, entities and unloading."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.api import EmbyAuthError, EmbyError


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
    }.items():
        assert hass.states.get(f"sensor.test_emby_{entity}").state == state
    assert hass.states.get("sensor.test_emby_books") is None  # Disabled by default

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_scan_button(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    call = ("button", "press", {"entity_id": "button.test_emby_scan_library"})

    await hass.services.async_call(*call, blocking=True)
    client.scan_library.assert_awaited_once()

    client.scan_library.side_effect = EmbyError("offline")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(*call, blocking=True)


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
