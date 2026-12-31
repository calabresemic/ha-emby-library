"""Constants for the Emby Library integration."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "emby_library"
PLATFORMS = [Platform.BUTTON, Platform.SENSOR]

LIBRARY_SCAN_INTERVAL = timedelta(minutes=15)
SESSIONS_SCAN_INTERVAL = timedelta(seconds=15)
