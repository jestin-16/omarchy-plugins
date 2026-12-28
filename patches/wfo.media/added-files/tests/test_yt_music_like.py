import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yt_music_like


def _create_zen_dir(base: Path):
    prof = base / "abc123.Default (release)"
    prof.mkdir(parents=True)
    (base / "profiles.ini").write_text(
        "[Install1]\nDefault=abc123.Default (release)\n\n"
        "[Profile0]\nName=Default\nIsRelative=1\nPath=abc123.Default (release)\nDefault=1\n",
        encoding="utf-8",
    )
    conn = sqlite3.connect(str(prof / "cookies.sqlite"))
    conn.execute(
        "CREATE TABLE moz_cookies ("
        "originAttributes TEXT, host TEXT, name TEXT, value TEXT, expiry INTEGER)"
    )
    future_ms = 9_999_999_999_000
    # Partitioned third-party cookie should be ignored in favor of unpartitioned jar.
    conn.execute(
        "INSERT INTO moz_cookies VALUES (?, ?, ?, ?, ?)",
        ("^partitionKey=%28https%2Cexample.com%29", ".youtube.com", "SID", "partitioned_sid", future_ms),
    )
    conn.execute(
        "INSERT INTO moz_cookies VALUES (?, ?, ?, ?, ?)",
        ("", ".youtube.com", "SAPISID", "test_sapisid", future_ms),
    )
    conn.execute(
        "INSERT INTO moz_cookies VALUES (?, ?, ?, ?, ?)",
        ("", ".youtube.com", "SID", "real_sid", future_ms),
    )
    conn.execute(
        "INSERT INTO moz_cookies VALUES (?, ?, ?, ?, ?)",
        ("", ".youtube.com", "VISITOR_INFO1_LIVE", "unneeded", future_ms),
    )
    conn.commit()
    conn.close()


class TestYtMusicLike(unittest.TestCase):
    def test_rejects_invalid_args_and_video_ids(self):
        self.assertEqual(yt_music_like.run("delete", "WKZO-CWeOVA")["error"], "invalid_action")
        self.assertEqual(yt_music_like.run("status", "bad/id")["error"], "invalid_video_id")
        self.assertEqual(yt_music_like.run("like", "short")["error"], "invalid_video_id")

    def test_loads_unpartitioned_zen_cookies_only(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _create_zen_dir(base)
            with mock.patch.dict(os.environ, {"ZEN_DIR": str(base)}):
                jar = yt_music_like._find_cookies()
        self.assertEqual(jar["SAPISID"], "test_sapisid")
        self.assertEqual(jar["SID"], "real_sid")
        self.assertNotIn("VISITOR_INFO1_LIVE", jar)

    def test_status_and_like_with_mocked_innertube(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _create_zen_dir(base)
            cfg = {
                "LOGGED_IN": True,
                "INNERTUBE_API_KEY": "AIzaTestKey123456",
                "INNERTUBE_CONTEXT": {"client": {"clientName": "WEB_REMIX"}},
                "SESSION_INDEX": 1,
                "DATASYNC_ID": "1234567890",
            }
            next_resp = {
                "playerOverlays": {
                    "playerOverlayRenderer": {
                        "actions": [
                            {
                                "likeButtonRenderer": {
                                    "target": {"videoId": "WKZO-CWeOVA"},
                                    "likeStatus": "INDIFFERENT",
                                }
                            }
                        ]
                    }
                }
            }
            with mock.patch.dict(os.environ, {"ZEN_DIR": str(base), "WFO_MEDIA_CACHE_DIR": str(base / "cache")}), \
                 mock.patch.object(yt_music_like, "_fetch_ytcfg", return_value=cfg) as fetch_mock:
                with mock.patch.object(yt_music_like, "_innertube_post", return_value=next_resp) as post_mock:
                    st = yt_music_like.run("status", "WKZO-CWeOVA")
                    self.assertEqual(st, {"ok": True, "videoId": "WKZO-CWeOVA", "likeStatus": "INDIFFERENT", "liked": False})
                    post_mock.assert_called_once()

                with mock.patch.object(yt_music_like, "_innertube_post", return_value={"actions": []}) as post_mock:
                    liked = yt_music_like.run("like", "WKZO-CWeOVA")
                    self.assertEqual(liked, {"ok": True, "videoId": "WKZO-CWeOVA", "likeStatus": "LIKE", "liked": True})
                    self.assertEqual(post_mock.call_args[0][0], "like/like")

                    unliked = yt_music_like.run("unlike", "WKZO-CWeOVA")
                    self.assertEqual(unliked, {"ok": True, "videoId": "WKZO-CWeOVA", "likeStatus": "INDIFFERENT", "liked": False})
                    self.assertEqual(post_mock.call_args[0][0], "like/removelike")

                # Three operations only fetched HTML config once thanks to ytcfg cache.
                self.assertEqual(fetch_mock.call_count, 1)

    def test_status_by_meta_resolves_from_history(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _create_zen_dir(base)
            cfg = {
                "LOGGED_IN": True,
                "INNERTUBE_API_KEY": "AIzaTestKey123456",
                "INNERTUBE_CONTEXT": {"client": {"clientName": "WEB_REMIX"}},
                "SESSION_INDEX": 1,
            }
            hist_resp = {
                "contents": [
                    {
                        "musicResponsiveListItemRenderer": {
                            "playlistItemData": {"videoId": "IJnjYpgSfjQ"},
                            "flexColumns": [
                                {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Delicate"}]}}},
                                {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Taylor Swift"}]}}},
                                {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "reputation"}]}}},
                            ],
                        }
                    }
                ]
            }
            next_resp = {
                "playerOverlays": {
                    "playerOverlayRenderer": {
                        "actions": [
                            {
                                "likeButtonRenderer": {
                                    "target": {"videoId": "IJnjYpgSfjQ"},
                                    "likeStatus": "LIKE",
                                }
                            }
                        ]
                    }
                }
            }

            seen_endpoints = []

            def fake_post(endpoint, _cfg, _cookies, _body, conn=None):
                seen_endpoints.append(endpoint)
                if endpoint == "browse":
                    return hist_resp
                if endpoint == "next":
                    return next_resp
                return {"contents": []}

            with mock.patch.dict(os.environ, {"ZEN_DIR": str(base), "WFO_MEDIA_CACHE_DIR": str(base / "cache")}), \
                 mock.patch.object(yt_music_like, "_fetch_ytcfg", return_value=cfg), \
                 mock.patch.object(yt_music_like, "_innertube_post", side_effect=fake_post):
                st = yt_music_like.run("status-by-meta", "Delicate", "Taylor Swift", "reputation")
                self.assertEqual(st, {"ok": True, "videoId": "IJnjYpgSfjQ", "likeStatus": "LIKE", "liked": True})
                # Second lookup hits tracks.json cache and skips search/browse completely.
                seen_endpoints.clear()
                st2 = yt_music_like.run("status-by-meta", "Delicate", "Taylor Swift", "reputation")
                self.assertEqual(st2, {"ok": True, "videoId": "IJnjYpgSfjQ", "likeStatus": "LIKE", "liked": True})
                self.assertEqual(seen_endpoints, ["next"])


if __name__ == "__main__":
    unittest.main()
