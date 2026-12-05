#!/usr/bin/env python3
"""
Spotify -> Slack status sync.

Polls Spotify for the currently playing track and mirrors it into your Slack
status. A status you set yourself is never overwritten: the sync only touches
a status that carries its own emoji (STATUS_EMOJI).

Configuration is read from environment variables (see README.md).
Uses only the Python standard library.
"""
from __future__ import annotations

import html
import json
import logging
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_PLAYING_URL = "https://api.spotify.com/v1/me/player/currently-playing"
SLACK_API = "https://slack.com/api"

# Slack rejects/truncates status_text longer than this.
SLACK_STATUS_MAX = 100

log = logging.getLogger("slack-spotify-sync")


# ── Config ───────────────────────────────────────────────────────────────────

class Config:
    def __init__(self) -> None:
        missing = [
            name
            for name in (
                "SPOTIFY_CLIENT_ID",
                "SPOTIFY_CLIENT_SECRET",
                "SPOTIFY_REFRESH_TOKEN",
                "SLACK_TOKEN",
            )
            if not os.environ.get(name)
        ]
        state_file = os.environ.get("STATE_FILE")
        self.state_file = Path(state_file) if state_file else None

        # A refresh token saved by an earlier run (Spotify may rotate it)
        # takes precedence over the one from the environment.
        saved = self._load_state().get("spotify_refresh_token")
        if saved and "SPOTIFY_REFRESH_TOKEN" in missing:
            missing.remove("SPOTIFY_REFRESH_TOKEN")
        if missing:
            sys.exit(f"Missing environment variables: {', '.join(missing)}")

        self.spotify_client_id = os.environ["SPOTIFY_CLIENT_ID"]
        self.spotify_client_secret = os.environ["SPOTIFY_CLIENT_SECRET"]
        self.spotify_refresh_token = saved or os.environ["SPOTIFY_REFRESH_TOKEN"]
        self.slack_token = os.environ["SLACK_TOKEN"]
        self.poll_interval = float(os.environ.get("POLL_INTERVAL", "15"))
        self.status_emoji = os.environ.get("STATUS_EMOJI", ":sm_music:")

    def _load_state(self) -> dict:
        if not self.state_file or not self.state_file.exists():
            return {}
        try:
            return json.loads(self.state_file.read_text())
        except (OSError, ValueError) as exc:
            log.warning("Could not read state file %s: %s", self.state_file, exc)
            return {}

    def save_refresh_token(self, token: str) -> None:
        self.spotify_refresh_token = token
        if not self.state_file:
            log.warning(
                "Spotify rotated the refresh token but STATE_FILE is not set; "
                "the new token is kept in memory only."
            )
            return
        try:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"spotify_refresh_token": token}))
            tmp.chmod(0o600)
            tmp.replace(self.state_file)
        except OSError as exc:
            log.warning("Could not write state file %s: %s", self.state_file, exc)


# ── HTTP ─────────────────────────────────────────────────────────────────────

class HTTPError(Exception):
    def __init__(self, status: int, body: str, retry_after: float | None = None):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


def http(method: str, url: str, *, headers: dict | None = None,
         data: bytes | None = None, timeout: float = 10) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        retry = exc.headers.get("Retry-After")
        raise HTTPError(exc.code, body, float(retry) if retry else None) from None


# ── Spotify ──────────────────────────────────────────────────────────────────

class SpotifyAuthRevoked(Exception):
    """The refresh token is no longer valid; a human has to re-authorise."""


class Spotify:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.access_token: str | None = None
        self.expires_at = 0.0

    def _refresh(self) -> None:
        body = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": self.cfg.spotify_refresh_token,
            "client_id": self.cfg.spotify_client_id,
            "client_secret": self.cfg.spotify_client_secret,
        }).encode()
        try:
            _, raw = http("POST", SPOTIFY_TOKEN_URL, data=body, headers={
                "Content-Type": "application/x-www-form-urlencoded",
            })
        except HTTPError as exc:
            if exc.status in (400, 401) and "invalid_grant" in exc.body:
                raise SpotifyAuthRevoked(exc.body) from None
            raise
        data = json.loads(raw)
        self.access_token = data["access_token"]
        # Refresh a minute early so a poll never races the expiry.
        self.expires_at = time.time() + int(data.get("expires_in", 3600)) - 60
        new_refresh = data.get("refresh_token")
        if new_refresh and new_refresh != self.cfg.spotify_refresh_token:
            log.info("Spotify rotated the refresh token.")
            self.cfg.save_refresh_token(new_refresh)
        log.info("Spotify access token refreshed.")

    def _token(self) -> str:
        if not self.access_token or time.time() >= self.expires_at:
            self._refresh()
        return self.access_token  # type: ignore[return-value]

    def current_track(self) -> str | None:
        """Return "Title — Artist" for the playing track, or None."""
        for attempt in range(2):
            try:
                status, raw = http("GET", SPOTIFY_PLAYING_URL, headers={
                    "Authorization": f"Bearer {self._token()}",
                })
                break
            except HTTPError as exc:
                if exc.status == 401 and attempt == 0:
                    self.access_token = None  # force a refresh and retry once
                    continue
                raise
        if status == 204 or not raw:
            return None
        data = json.loads(raw)
        if not data.get("is_playing") or data.get("currently_playing_type") != "track":
            return None
        item = data.get("item") or {}
        title = item.get("name")
        if not title:
            return None
        artists = ", ".join(a["name"] for a in item.get("artists", []) if a.get("name"))
        return f"{title} — {artists}" if artists else title


# ── Slack ────────────────────────────────────────────────────────────────────

def normalize(text: str) -> str:
    """Bring a status into a comparable form.

    Slack returns status_text with &, < and > escaped as &amp;, &lt; and &gt;,
    so "Tom & Jerry" comes back as "Tom &amp; Jerry". Comparing that raw value
    with what we sent is what made the old version think the status had been
    set by someone else and leave it stuck.
    """
    return html.unescape(text or "").strip()


def truncate(text: str, limit: int = SLACK_STATUS_MAX) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class Slack:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg

    def _call(self, method: str, payload: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.cfg.slack_token}"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(payload).encode()
        _, raw = http("POST" if data else "GET", f"{SLACK_API}/{method}",
                      headers=headers, data=data)
        resp = json.loads(raw)
        if not resp.get("ok"):
            raise RuntimeError(f"Slack {method} error: {resp.get('error')}")
        return resp

    def get_status(self) -> tuple[str, str]:
        profile = self._call("users.profile.get")["profile"]
        return normalize(profile.get("status_text", "")), profile.get("status_emoji", "")

    def set_status(self, text: str, emoji: str) -> None:
        self._call("users.profile.set", {"profile": {
            "status_text": text,
            "status_emoji": emoji,
            "status_expiration": 0,
        }})


# ── Main loop ────────────────────────────────────────────────────────────────

class Syncer:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.spotify = Spotify(cfg)
        self.slack = Slack(cfg)

    def tick(self) -> None:
        track = self.spotify.current_track()
        desired = truncate(track) if track else ""

        current_text, current_emoji = self.slack.get_status()
        ours = current_emoji == self.cfg.status_emoji
        if current_text and not ours:
            log.debug("Slack has a status of your own (%r); leaving it.", current_text)
            return
        if not ours and not desired:
            return  # nothing of ours to clear

        if normalize(desired) == current_text:
            return  # already up to date

        if desired:
            log.info("Now playing: %s", desired)
            self.slack.set_status(desired, self.cfg.status_emoji)
        else:
            log.info("Playback stopped; clearing status.")
            self.slack.set_status("", "")

    def run(self) -> None:
        log.info("slack-spotify-sync starting (poll every %ss).", self.cfg.poll_interval)
        failures = 0
        while True:
            delay = self.cfg.poll_interval
            try:
                self.tick()
                failures = 0
            except SpotifyAuthRevoked as exc:
                log.error(
                    "Spotify refused the refresh token (%s). Run setup_tokens.py "
                    "to authorise again and update SPOTIFY_REFRESH_TOKEN.", exc,
                )
                sys.exit(2)
            except HTTPError as exc:
                failures += 1
                if exc.status == 429:
                    delay = max(delay, exc.retry_after or 30)
                    log.warning("Rate limited; waiting %ss.", delay)
                else:
                    log.warning("HTTP error: %s", exc)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                failures += 1
                log.warning("Network error: %s", exc)
            except Exception:  # noqa: BLE001 - keep the loop alive
                failures += 1
                log.exception("Unexpected error")
            if failures:
                # Back off on repeated failures, up to 5 minutes.
                delay = max(delay, min(300, self.cfg.poll_interval * 2 ** min(failures, 5)))
            time.sleep(delay)


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
        stream=sys.stdout,
    )
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    Syncer(Config()).run()


if __name__ == "__main__":
    main()
