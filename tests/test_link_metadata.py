import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import link_metadata as lm

BANDCAMP_ALBUM_HTML = (
    "<html><head><meta property='og:title' content='Isles, by Bicep'></head>"
    '<script type="application/ld+json">{"@type": "MusicAlbum", "name": "Isles", '
    '"byArtist": {"@type": "MusicGroup", "name": "Bicep"}}</script></html>'
)
BANDCAMP_TRACK_HTML = (
    "<html>"
    '<script type="application/ld+json">{"@type": "MusicRecording", "name": "Atlas", '
    '"byArtist": {"@type": "MusicGroup", "name": "Bicep"}}</script></html>'
)
BANDCAMP_LEGACY_HTML = (
    "<html><script>var TralbumData = {\"artist\": \"Wraz.\", \"album_title\": \"Thump\", "
    "\"trackinfo\": [{\"title\": \"Thump\"}]};</script></html>"
)


class LinkMetadataTests(unittest.TestCase):
    def test_bandcamp_album_page_jsonld(self):
        with mock.patch.object(lm, "_get_text", return_value=BANDCAMP_ALBUM_HTML):
            out = lm.extract("https://wraz.bandcamp.com/album/thump")
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Isles")
        self.assertEqual(out["kind"], "album")

    def test_bandcamp_track_page_jsonld(self):
        with mock.patch.object(lm, "_get_text", return_value=BANDCAMP_TRACK_HTML):
            out = lm.extract("https://wraz.bandcamp.com/track/thump")
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Atlas")
        self.assertEqual(out["kind"], "track")

    def test_bandcamp_legacy_tralbumdata_still_works(self):
        with mock.patch.object(lm, "_get_text", return_value=BANDCAMP_LEGACY_HTML):
            out = lm.extract("https://wraz.bandcamp.com/album/thump")
        self.assertEqual(out["artist"], "Wraz.")
        self.assertEqual(out["title"], "Thump")
        self.assertEqual(out["kind"], "album")

    def test_bandcamp_og_title_by_artist_fallback(self):
        html = "<meta property='og:title' content='Isles, by Bicep'>"
        with mock.patch.object(lm, "_get_text", return_value=html):
            out = lm.extract("https://bicep.bandcamp.com/album/isles")
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Isles")

    def test_spotify_album_uses_subtitle_artist(self):
        if True:  # keep indentation stable
            fake = {
                "source": "spotify", "kind": "album", "id": "x",
                "artist": "Pitbull", "title": "Global Warming", "album": "",
                "duration": 0, "release_date": "",
            }
            with mock.patch(
                "track_resolver.spotify_metadata", return_value=fake
            ) as meta:
                out = lm._spotify("https://open.spotify.com/album/x")
            meta.assert_called_once()
            self.assertEqual(out["artist"], "Pitbull")
            self.assertEqual(out["title"], "Global Warming")
            self.assertEqual(out["kind"], "album")

    def test_spotify_empty_entity_returns_none(self):
        fake = {"source": "spotify", "kind": "album", "artist": "", "title": ""}
        with mock.patch("track_resolver.spotify_metadata", return_value=fake):
            self.assertIsNone(lm._spotify("https://open.spotify.com/album/x"))

    def test_deezer_url_uses_api(self):
        with mock.patch.object(
            lm,
            "_get_json",
            return_value={"title": "Thump", "artist": {"name": "Wraz."}},
        ) as get_json:
            out = lm.extract("https://www.deezer.com/track/12345")
        get_json.assert_called_once_with("https://api.deezer.com/track/12345")
        self.assertEqual(out["artist"], "Wraz.")
        self.assertEqual(out["title"], "Thump")
        self.assertEqual(out["kind"], "track")

    def test_apple_music_uses_itunes_lookup(self):
        with mock.patch.object(
            lm,
            "_get_json",
            return_value={
                "results": [
                    {
                        "wrapperType": "collection",
                        "artistName": "Wraz.",
                        "collectionName": "Thump",
                    }
                ]
            },
        ):
            out = lm.extract("https://music.apple.com/us/album/thump/1234")
        self.assertEqual(out["artist"], "Wraz.")
        self.assertEqual(out["title"], "Thump")
        self.assertEqual(out["kind"], "album")

    def test_apple_track_link_prefers_i_param(self):
        # /album/<slug>/<albumId>?i=<trackId> must resolve the TRACK, not the album.
        with mock.patch.object(
            lm,
            "_get_json",
            side_effect=lambda u: {
                "1361787354": {
                    "results": [{
                        "wrapperType": "track",
                        "artistName": "CCFX",
                        "trackName": "The One to Wait (Sunday of Existence Mix)",
                    }]
                },
                "1361787353": {
                    "results": [{
                        "wrapperType": "collection",
                        "artistName": "CCFX",
                        "collectionName": "The Remixes - EP",
                    }]
                },
            }[u.rsplit("=", 1)[-1]],
        ) as get_json:
            out = lm.extract(
                "https://music.apple.com/us/album/the-one-to-wait-sunday-of-existence-mix/1361787353?i=1361787354"
            )
        self.assertEqual(out["artist"], "CCFX")
        self.assertEqual(out["title"], "The One to Wait (Sunday of Existence Mix)")
        self.assertEqual(out["kind"], "track")
        # the track id was looked up, never the album id
        self.assertEqual(get_json.call_args_list[0].args[0].endswith("1361787354"), True)

    def test_apple_album_link_without_i_still_album(self):
        with mock.patch.object(
            lm,
            "_get_json",
            return_value={"results": [{
                "wrapperType": "collection",
                "artistName": "Wayne Shorter",
                "collectionName": "JuJu",
            }]},
        ):
            out = lm.extract("https://music.apple.com/us/album/juju/1444117518")
        self.assertEqual(out["artist"], "Wayne Shorter")
        self.assertEqual(out["title"], "JuJu")
        self.assertEqual(out["kind"], "album")

    def test_oembed_provider(self):
        with mock.patch.object(
            lm, "_get_json", return_value={"title": "Thump", "author_name": "Wraz."}
        ):
            out = lm.extract("https://www.youtube.com/watch?v=abc12345")
        self.assertEqual(out["artist"], "Wraz.")
        self.assertEqual(out["title"], "Thump")

    def test_generic_page_og_title(self):
        html = "<meta property='og:site_name' content='Wraz.'>" "<meta property='og:title' content='Thump'>"
        with mock.patch.object(lm, "_get_text", return_value=html):
            out = lm.extract("https://example.com/thump")
        self.assertEqual(out["artist"], "Wraz.")
        self.assertEqual(out["title"], "Thump")

    def test_unparseable_page_returns_none(self):
        with mock.patch.object(lm, "_get_text", return_value=""):
            self.assertIsNone(lm.extract("https://example.com/nothing"))

    def test_non_url_returns_none(self):
        self.assertIsNone(lm.extract("not a url"))


if __name__ == "__main__":
    unittest.main()
