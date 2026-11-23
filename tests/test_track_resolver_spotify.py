import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import track_resolver
import streamrip_manager


class SpotifyMetadataTests(unittest.TestCase):
    def test_embed_entity_supplies_artist_title_and_duration(self):
        entity = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {
                            "entity": {
                                "type": "track",
                                "name": "Get Lucky",
                                "id": "abc123",
                                "artists": [{"name": "Daft Punk"}, {"name": "Pharrell Williams"}],
                                "albumOfTrack": {"name": "Random Access Memories"},
                                "duration": 369000,
                                "releaseDate": {"isoString": "2013-05-17T00:00:00Z"},
                            }
                        }
                    }
                }
            }
        }
        html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(entity)}</script>'
        response = mock.MagicMock()
        response.read.return_value = html.encode()
        response.__enter__.return_value = response
        with mock.patch.object(track_resolver.urllib.request, "urlopen", return_value=response):
            meta = track_resolver.spotify_metadata(
                "https://open.spotify.com/track/abc123?si=ignored"
            )
        self.assertEqual(meta["artist"], "Daft Punk, Pharrell Williams")
        self.assertEqual(meta["title"], "Get Lucky")
        self.assertEqual(meta["duration"], 369)
        self.assertEqual(meta["kind"], "track")

    def test_non_spotify_url_returns_none(self):
        self.assertIsNone(track_resolver.spotify_metadata("https://tidal.com/track/1"))


class PurchaseLinkTests(unittest.TestCase):
    def test_exact_apple_match_becomes_purchase_link(self):
        hit = {
            "artist": "Portway",
            "title": "Iridium",
            "purchase_url": "https://music.apple.com/us/album/iridium/1810085279?i=1810085281",
        }
        with mock.patch.object(track_resolver, "itunes_search", return_value=[hit]), mock.patch.object(
            track_resolver, "_get", return_value=None
        ), mock.patch.dict(track_resolver.os.environ, {}, clear=True):
            links = track_resolver.purchase_links("Portway", "Iridium")
        self.assertEqual(
            links,
            [
                {
                    "provider": "Apple Music",
                    "url": "https://music.apple.com/us/album/iridium/1810085279?i=1810085281",
                }
            ],
        )

    def test_wrong_track_apple_match_is_ignored(self):
        hit = {
            "artist": "Different Artist",
            "title": "Iridium",
            "purchase_url": "https://music.apple.com/wrong",
        }
        with mock.patch.object(track_resolver, "itunes_search", return_value=[hit]), mock.patch.object(
            track_resolver, "_get", return_value=None
        ), mock.patch.dict(track_resolver.os.environ, {}, clear=True):
            links = track_resolver.purchase_links("Portway", "Iridium")
        self.assertEqual(links, [])


class StreamripResultMappingTests(unittest.TestCase):
    def test_verified_qobuz_match_becomes_canonical_url(self):
        result = {
            "store_ids": {"qobuz": "8767428", "deezer": "123"},
            "status": "ok",
        }
        with mock.patch.object(streamrip_manager, "ready_sources", return_value={"qobuz"}):
            source, url = streamrip_manager.download_url_for_result(result)
        self.assertEqual(source, "qobuz")
        self.assertEqual(url, "https://play.qobuz.com/track/8767428")

    def test_no_ready_source_returns_empty(self):
        with mock.patch.object(streamrip_manager, "ready_sources", return_value=set()):
            source, url = streamrip_manager.download_url_for_result(
                {"store_ids": {"qobuz": "1"}}
            )
        self.assertEqual((source, url), ("", ""))


if __name__ == "__main__":
    unittest.main()
