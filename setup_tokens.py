#!/usr/bin/env python3
"""
One-time Spotify authorisation. Run it on a machine with a browser:

    source .env && python3 setup_tokens.py

It opens Spotify's consent page, catches the redirect on
http://127.0.0.1:8327/callback/spotify (this must be listed as a Redirect URI
in your Spotify app's settings) and prints, on stdout:

    SPOTIFY_REFRESH_TOKEN=...
    SPOTIFY_REFRESH_TOKEN_EXPIRES=YYYY-MM-DD

Put those in the app's environment yourself. Spotify expires refresh tokens
6 months after you authorise (refreshing does not extend it), so run this
again before that date. Everything else the script says goes to stderr, so
`python3 setup_tokens.py > tokens.env` captures only the two lines.

The Slack token is the "User OAuth Token" (xoxp-...) from
https://api.slack.com/apps -> your app -> OAuth & Permissions, with the user
scopes users.profile:read and users.profile:write.
"""
from __future__ import annotations

import datetime
import html
import json
import os
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

HOST, PORT = "127.0.0.1", 8327
REDIRECT_URI = f"http://{HOST}:{PORT}/callback/spotify"
SCOPES = "user-read-currently-playing user-read-playback-state"

_result: dict = {}
_done = threading.Event()


def _take(query: str) -> bool:
    """Record a callback query string; True if it held a code or an error."""
    params = dict(urllib.parse.parse_qsl(query))
    if "code" not in params and "error" not in params:
        return False
    if not _done.is_set():
        _result.update(params)
        _done.set()
    return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the terminal quiet
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback/spotify" or not _take(parsed.query):
            self._respond(404, "Unknown path.")
        elif "error" in _result:
            self._respond(400, f"Spotify returned an error: {_result['error']}")
        else:
            self._respond(200, "Spotify authorised. You can close this tab.")

    def _respond(self, status: int, msg: str):
        body = f"<html><body><p>{html.escape(msg)}</p></body></html>".encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _read_pasted_urls() -> None:
    """Fallback: accept the redirect URL pasted from the browser's address bar.

    Needed when the browser can't reach this script, e.g. when it runs on
    another machine over SSH, where 127.0.0.1 is not the browser's machine.
    """
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        if _take(urllib.parse.urlparse(line).query or line.lstrip("?")):
            return
        print("That doesn't contain code= or error=; paste the whole URL.", file=sys.stderr)


def main() -> None:
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if not client_id or not client_secret:
        sys.exit("Set SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET first (source .env).")

    # Listen before sending the browser off, so a fast redirect can't miss us.
    server = None
    try:
        server = HTTPServer((HOST, PORT), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    except OSError as exc:
        print(f"Can't listen on {HOST}:{PORT} ({exc}); use the paste fallback.", file=sys.stderr)

    state = secrets.token_urlsafe(16)
    url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
    })
    print(f"Open this URL if your browser doesn't open by itself:\n  {url}\n", file=sys.stderr)
    print(
        "Waiting for Spotify to redirect back. If the browser says it can't "
        "connect to 127.0.0.1, copy the whole URL from its address bar, paste "
        "it here and press Enter (within 10 minutes).",
        file=sys.stderr,
    )
    webbrowser.open(url)

    threading.Thread(target=_read_pasted_urls, daemon=True).start()
    _done.wait()
    if server:
        server.shutdown()
        server.server_close()

    if "error" in _result:
        sys.exit(f"Spotify returned an error: {_result['error']}")
    if _result.get("state") != state:
        sys.exit("State mismatch (that URL is from a different run); run the script again.")

    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": _result["code"],
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "client_secret": client_secret,
    }).encode()
    req = urllib.request.Request(
        "https://accounts.spotify.com/api/token", data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        sys.exit(f"Spotify rejected the code: {exc.read().decode('utf-8', 'replace')}")

    # Spotify says 6 months; give a few days of margin.
    expires = datetime.date.today() + datetime.timedelta(days=180)
    print("Spotify authorised.", file=sys.stderr)
    print(f"SPOTIFY_REFRESH_TOKEN={data['refresh_token']}")
    print(f"SPOTIFY_REFRESH_TOKEN_EXPIRES={expires.isoformat()}")


if __name__ == "__main__":
    main()
