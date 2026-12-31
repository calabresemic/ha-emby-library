# Emby Library for Home Assistant (unofficial)

[![Validate](https://github.com/calabresemic/ha-emby-library/actions/workflows/validate.yml/badge.svg)](https://github.com/calabresemic/ha-emby-library/actions/workflows/validate.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)

Library and server information from your [Emby](https://emby.media) server, as a companion to Home
Assistant's built-in [Emby integration](https://www.home-assistant.io/integrations/emby).

The built-in integration provides the media players. This one uses its own domain, `emby_library`,
and adds what the built-in one leaves out, so you can run either or both.

> **Early development.** Not affiliated with Emby. The Emby name and logo belong to their owner.

## Install

### HACS
1. HACS → ⋮ → **Custom repositories** → add `https://github.com/calabresemic/ha-emby-library`, type **Integration**.
2. Install **Emby Library**, then restart Home Assistant.

### Manual
Copy `custom_components/emby_library` to `/config/custom_components/emby_library`, then restart.

Requires Home Assistant 2026.10 or newer.

## Set up
1. In the Emby server dashboard, create an API key under **Advanced → API Keys**.
2. In Home Assistant, go to **Settings → Devices & services → Add integration → Emby Library**.
3. Enter the server URL, such as `http://192.168.1.10:8096`, and the API key.

An Emby API key grants administrator access to the server. Home Assistant stores it in its
configuration, so use a separate key that you can revoke.

## Entities

| Entity | What it is | Updated |
|---|---|---|
| Movies · TV series · Episodes · Albums · Songs | Library counts | Every 5 minutes |
| Artists · Music videos · Collections · Books | Library counts, disabled by default | Every 5 minutes |
| Latest movie · Latest episode · Latest album | The newest item, with the last 10 in the `items` attribute | Every 5 minutes |
| Active streams | Sessions playing or paused | Live |
| Transcoding streams | Active streams that the server is transcoding | Live |
| Update available | Whether Emby reports a newer server version | Every 5 minutes |
| Restart pending | Whether Emby needs a restart to finish a change | Live |
| Scan library (button) | Starts a scan of all libraries | – |
| Restart server (button) | Restarts Emby, which **interrupts anything playing** | – |

Each **Latest** sensor starts disabled if your library has nothing for it to show when the integration
is first set up. You can enable it later from the device page.

The restart button is unavailable if Emby reports that it cannot restart itself.

### Live updates
Emby pushes stream changes and restart notices over a WebSocket. If that connection drops or a proxy
blocks it, the integration polls instead (streams every 15 seconds, server status every minute) and
keeps trying to reconnect.

If you also use the built-in Emby integration, it may show this connection as an idle player named
"Home Assistant". You can disable that entity.

### Notify when a movie is added
```yaml
triggers:
  - trigger: state
    entity_id: sensor.YOUR_SERVER_latest_movie
    not_from: [unavailable, unknown]
    not_to: [unavailable, unknown]
actions:
  - action: notify.notify
    data:
      message: "New on Emby: {{ trigger.to_state.state }}"
```
If several movies arrive within 5 minutes, this fires once, for the newest.

### Restart Emby overnight when it needs it
```yaml
triggers:
  - trigger: time
    at: "00:00:00"
conditions:
  - condition: state
    entity_id: binary_sensor.YOUR_SERVER_restart_pending
    state: "on"
actions:
  # Wait until nothing has been playing for 5 minutes, or give up at 5 AM
  - wait_template: >-
      {% set streams = 'sensor.YOUR_SERVER_active_streams' %}
      {{ is_state(streams, '0')
         and now() - states[streams].last_changed >= timedelta(minutes=5) }}
    timeout: "05:00:00"
    continue_on_timeout: false
  - condition: state
    entity_id: binary_sensor.YOUR_SERVER_restart_pending
    state: "on"
  - action: button.press
    target:
      entity_id: button.YOUR_SERVER_restart_server
mode: single
```
Paused streams count as playing. Live TV recordings may not, so this could interrupt one.

## Media browser
Off by default. To turn it on, go to **Settings → Devices & services → Emby Library → Configure** and
select **Browse and play media**.

Then open **Media → Emby** to browse your libraries and play from them, in the browser or on a media
player. Home Assistant lists **Emby** there even while this is off, but nothing can be opened or played.

- Use search on the first page to search everything, or inside a library to search just that library.
- Media players get the original file, so they must support its format.
- In the browser, formats it can't play (such as MKV or HEVC) are converted by Emby. That uses the
  server's CPU or GPU, and you can't skip ahead in a converted stream.
- Images and streams pass through Home Assistant, so your Emby API key is never sent to a browser or
  player.
- **Anyone who can sign in to this Home Assistant can browse and play every library.** Emby's per-user
  library access and parental controls don't apply, because the API key belongs to no user.

## Reporting a problem
Please [open an issue](https://github.com/calabresemic/ha-emby-library/issues) and attach the diagnostics
file: **Settings → Devices & services → Emby Library → ⋮ → Download diagnostics**.

This integration's part of the file has versions, library counts, connection status and how each stream
is playing. It leaves out your server's address, API key, user and device names, and media titles.
Home Assistant adds general details about your system, such as your other custom integrations, so look
through the file before you post it.

## Development
The tests need Python 3.14.2 or newer on Linux, macOS or WSL:

```sh
pip install -r requirements_test.txt
ruff check . && ruff format --check . && pytest
```

[`api.py`](custom_components/emby_library/api.py) is a small client for the
[Emby REST API](https://dev.emby.media/doc/restapi/index.html) with no Home Assistant dependency.
See the [endpoint reference](https://dev.emby.media/reference/index.html).
