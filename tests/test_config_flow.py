"""Test setup and reauthentication."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.api import EmbyAuthError, EmbyError, ServerInfo
from custom_components.emby_library.const import CONF_MEDIA_BROWSING, DOMAIN
from custom_components.emby_library.coordinator import media_browsing_enabled

from .conftest import ENTRY_DATA


async def _submit(hass: HomeAssistant, data: dict) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def test_user_flow(hass: HomeAssistant, client: AsyncMock) -> None:
    result = await _submit(
        hass, {**ENTRY_DATA, CONF_URL: "http://emby.test:8096/emby/"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test Emby"
    assert result["data"] == ENTRY_DATA
    assert result["result"].unique_id == "server-1"
    assert not media_browsing_enabled(result["result"])  # Off until chosen


@pytest.mark.parametrize(
    ("error", "expected"),
    [(EmbyAuthError(), "invalid_auth"), (EmbyError(), "cannot_connect")],
)
async def test_user_flow_recovers(
    hass: HomeAssistant, client: AsyncMock, error: EmbyError, expected: str
) -> None:
    client.get_server_info.side_effect = error
    result = await _submit(hass, ENTRY_DATA)
    assert result["errors"] == {"base": expected}

    client.get_server_info.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], ENTRY_DATA
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_invalid_url(hass: HomeAssistant, client: AsyncMock) -> None:
    result = await _submit(hass, {**ENTRY_DATA, CONF_URL: "emby.test"})
    assert result["errors"] == {CONF_URL: "invalid_url"}


async def test_already_configured(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await _submit(hass, ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("server_id", "reason", "key"),
    [
        ("server-1", "reauth_successful", "new-key"),
        ("server-2", "wrong_server", "test-key"),
    ],
)
async def test_reauth(
    hass: HomeAssistant,
    client: AsyncMock,
    config_entry: MockConfigEntry,
    server_id: str,
    reason: str,
    key: str,
) -> None:
    config_entry.add_to_hass(hass)
    client.get_server_info.return_value = ServerInfo(server_id, "Test Emby", None)
    result = await config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "new-key"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == reason
    assert config_entry.data[CONF_API_KEY] == key


async def test_options(hass: HomeAssistant, client: AsyncMock) -> None:
    entry = (await _submit(hass, ENTRY_DATA))["result"]
    for enabled in (True, False):
        client.get_server_info.reset_mock()
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_MEDIA_BROWSING: enabled}
        )
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        client.get_server_info.assert_awaited_once()  # Reloaded
        assert media_browsing_enabled(entry) is enabled
