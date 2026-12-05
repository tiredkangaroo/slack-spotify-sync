import html
import os
import unittest
from unittest import mock

import sync

ENV = {
    "SPOTIFY_CLIENT_ID": "id",
    "SPOTIFY_CLIENT_SECRET": "secret",
    "SPOTIFY_REFRESH_TOKEN": "refresh",
    "SLACK_TOKEN": "xoxp-test",
}


class FakeSlack:
    """Stores status the way Slack does: &, < and > come back escaped."""

    def __init__(self, text="", emoji=""):
        self.text, self.emoji, self.sets = text, emoji, 0

    def get_status(self):
        return sync.normalize(html.escape(self.text, quote=False)), self.emoji

    def set_status(self, text, emoji):
        self.text, self.emoji = text, emoji
        self.sets += 1


class FakeSpotify:
    def __init__(self):
        self.track = None

    def current_track(self):
        return self.track


def make_syncer(slack):
    with mock.patch.dict(os.environ, ENV, clear=True):
        s = sync.Syncer(sync.Config())
    s.slack, s.spotify = slack, FakeSpotify()
    return s


class SyncTests(unittest.TestCase):
    def test_ampersand_track_moves_on(self):
        slack = FakeSlack()
        s = make_syncer(slack)
        s.spotify.track = "Tom & Jerry <live> — A & B"
        s.tick()
        self.assertEqual(slack.text, "Tom & Jerry <live> — A & B")
        s.tick()  # same track: no redundant update
        self.assertEqual(slack.sets, 1)
        s.spotify.track = "Next Song — C"
        s.tick()
        self.assertEqual(slack.text, "Next Song — C")
        s.spotify.track = None
        s.tick()
        self.assertEqual((slack.text, slack.emoji), ("", ""))

    def test_own_status_is_left_alone(self):
        slack = FakeSlack("In a meeting", ":calendar:")
        s = make_syncer(slack)
        s.spotify.track = "Song — Artist"
        s.tick()
        self.assertEqual(slack.text, "In a meeting")
        s.spotify.track = None
        s.tick()
        self.assertEqual(slack.text, "In a meeting")
        self.assertEqual(slack.sets, 0)

    def test_stale_status_from_before_restart_is_cleared(self):
        slack = FakeSlack("Old & Stale — X", ":sm_music:")
        s = make_syncer(slack)
        s.tick()
        self.assertEqual((slack.text, slack.emoji), ("", ""))

    def test_long_titles_are_truncated(self):
        slack = FakeSlack()
        s = make_syncer(slack)
        s.spotify.track = "x" * 150
        s.tick()
        self.assertLessEqual(len(slack.text), sync.SLACK_STATUS_MAX)
        s.tick()
        self.assertEqual(slack.sets, 1)


class ExpiryTests(unittest.TestCase):
    def _cfg(self, expires):
        with mock.patch.dict(os.environ, dict(ENV, SPOTIFY_REFRESH_TOKEN_EXPIRES=expires), clear=True):
            return sync.Config()

    def test_warns_when_close_to_expiry(self):
        soon = (sync.datetime.date.today() + sync.datetime.timedelta(days=3)).isoformat()
        with self.assertLogs(sync.log, "WARNING") as logs:
            self._cfg(soon).warn_if_token_expiring()
        self.assertIn("expires in 3 day", logs.output[0])

    def test_quiet_when_far_from_expiry(self):
        later = (sync.datetime.date.today() + sync.datetime.timedelta(days=100)).isoformat()
        with mock.patch.object(sync.log, "warning") as warn:
            self._cfg(later).warn_if_token_expiring()
        warn.assert_not_called()

    def test_bad_date_is_ignored(self):
        with self.assertLogs(sync.log, "WARNING"):
            cfg = self._cfg("next tuesday")
        self.assertIsNone(cfg.refresh_token_expires)


if __name__ == "__main__":
    unittest.main()
