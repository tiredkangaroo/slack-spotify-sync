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
| `STATE_FILE` | no | Path where a rotated Spotify refresh token is saved (e.g. `/data/state.json` on a volume) |
| `POLL_INTERVAL` | no | Seconds between polls, default `15` |
| `STATUS_EMOJI` | no | Default `:sm_music:`; also marks a status as owned by the sync |
| `LOG_LEVEL` | no | Default `INFO` |

## Getting a Spotify refresh token

Your Spotify app must list `http://127.0.0.1:8327/callback/spotify` as a
Redirect URI. Then:

```bash
source .env && python3 setup_tokens.py
```

If the container exits with `Spotify refused the refresh token`, the token was
revoked: run this again and update the secret.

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
