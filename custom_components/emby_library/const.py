"""Constants for the Emby Library integration."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "emby_library"
CONF_MEDIA_BROWSING = "media_browsing"

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

LIBRARY_SCAN_INTERVAL = timedelta(minutes=5)
SERVER_SCAN_INTERVAL = timedelta(minutes=1)
SESSIONS_SCAN_INTERVAL = timedelta(seconds=15)
# Safety check for the server and sessions while live updates are connected
PUSH_SCAN_INTERVAL = timedelta(minutes=5)
