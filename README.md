# slack-spotify-sync

Mirrors the track you're playing on Spotify into your Slack status
(`Title — Artist` with the `:sm_music:` emoji), and clears it when playback
stops. A status you set yourself (any other emoji) is never touched.

## Configuration

| Variable | Required | Description |
| --- | --- | --- |
| `SPOTIFY_CLIENT_ID` | yes | Spotify app client ID |
| `SPOTIFY_CLIENT_SECRET` | yes | Spotify app client secret |
| `SPOTIFY_REFRESH_TOKEN` | yes | From `setup_tokens.py` |
| `SLACK_TOKEN` | yes | Slack User OAuth Token (`xoxp-…`) with `users.profile:read` and `users.profile:write` |
| `SPOTIFY_REFRESH_TOKEN_EXPIRES` | no | `YYYY-MM-DD` from `setup_tokens.py`; the app warns 14 days ahead |
| `POLL_INTERVAL` | no | Seconds between polls, default `15` |
| `STATUS_EMOJI` | no | Default `:sm_music:`; also marks a status as owned by the sync |
| `LOG_LEVEL` | no | Default `INFO` |

## Getting a Spotify refresh token

Your Spotify app must list `http://127.0.0.1:8327/callback/spotify` as a
Redirect URI. Then:

```bash
source .env && python3 setup_tokens.py
```

It prints `SPOTIFY_REFRESH_TOKEN=…` and `SPOTIFY_REFRESH_TOKEN_EXPIRES=…` on
stdout; put them in the app's environment.

Spotify refresh tokens [expire 6 months after authorisation](https://developer.spotify.com/blog/2026-06-18-refresh-token-expiration),
and refreshing doesn't extend them. When one expires the container logs
`Spotify refused the refresh token` and exits; run the script again and
update the environment.

## Running

```bash
source .env && python3 sync.py
```

Tests: `python3 -m unittest -v test_sync`

## Docker image

Every push to `main` builds `ghcr.io/tiredkangaroo/slack-spotify-sync` for
`linux/amd64` and `linux/arm64` (tags: `latest`, `sha-<commit>`, and the
version for `v*` tags). Pass the variables above as environment variables,
for example from a Kubernetes Secret. Run one replica only.
