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
| Movies · TV series · Episodes · Albums · Songs | Library counts | Every 15 minutes |
| Artists · Music videos · Collections · Books | Library counts, disabled by default | Every 15 minutes |
| Active streams | Sessions playing or paused | Every 15 seconds |
| Transcoding streams | Active streams that the server is transcoding | Every 15 seconds |
| Update available | Whether Emby reports a newer server version | Every minute |
| Restart pending | Whether Emby needs a restart to finish a change | Every minute |
| Scan library (button) | Starts a scan of all libraries | – |
| Restart server (button) | Restarts Emby, which **interrupts anything playing** | – |

The restart button is unavailable if Emby reports that it cannot restart itself.

## Media browser
Off by default. To turn it on, go to **Settings → Devices & services → Emby Library → Configure** and
select **Browse and play media**.

Then open **Media → Emby** to browse your libraries and play from them, in the browser or on a media
player. Home Assistant lists **Emby** there even while this is off, but nothing can be opened or played.

- Media players get the original file, so they must support its format.
- In the browser, formats it can't play (such as MKV or HEVC) are converted by Emby. That uses the
  server's CPU or GPU, and you can't skip ahead in a converted stream.
- Images and streams pass through Home Assistant, so your Emby API key is never sent to a browser or
  player.
- **Anyone who can sign in to this Home Assistant can browse and play every library.** Emby's per-user
  library access and parental controls don't apply, because the API key belongs to no user.

## Roadmap
- [ ] Search in the media browser
- [ ] Recently added media
- [ ] Push updates over Emby's WebSocket in place of polling sessions
- [ ] Diagnostics download

## Development
The tests need Python 3.14.2 or newer on Linux, macOS or WSL:

```sh
pip install -r requirements_test.txt
ruff check . && ruff format --check . && pytest
```

[`api.py`](custom_components/emby_library/api.py) is a small client for the
[Emby REST API](https://dev.emby.media/doc/restapi/index.html) with no Home Assistant dependency.
See the [endpoint reference](https://dev.emby.media/reference/index.html).
