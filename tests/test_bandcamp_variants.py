"""Alternate Bandcamp page variants — the parser must survive all of them."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import link_metadata as lm


def bandcamp(url, html):
    with mock.patch.object(lm, "_get_text", return_value=html):
        return lm.extract(url)


class BandcampVariantTests(unittest.TestCase):
    def test_jsonld_object_album(self):
        html = (
            '<script type="application/ld+json">{"@type": "MusicAlbum", '
            '"name": "Isles", "byArtist": {"name": "Bicep"}}</script>'
        )
        out = bandcamp("https://bicep.bandcamp.com/album/isles", html)
        self.assertEqual(out, {"artist": "Bicep", "title": "Isles", "kind": "album"})

    def test_jsonld_object_track(self):
        html = (
            '<script type="application/ld+json">{"@type": "MusicRecording", '
            '"name": "Atlas", "byArtist": {"name": "Bicep"}}</script>'
        )
        out = bandcamp("https://bicep.bandcamp.com/track/atlas", html)
        self.assertEqual(out, {"artist": "Bicep", "title": "Atlas", "kind": "track"})

    def test_jsonld_array(self):
        html = (
            '<script type="application/ld+json">[{"@type": "WebSite"},'
            '{"@type": "MusicAlbum", "name": "Isles", "byArtist": {"name": "Bicep"}}]</script>'
        )
        out = bandcamp("https://bicep.bandcamp.com/album/isles", html)
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Isles")
        self.assertEqual(out["kind"], "album")

    def test_jsonld_graph_wrapper(self):
        html = (
            '<script type="application/ld+json">{"@context": "https://schema.org", "@graph": ['
            '{"@type": "MusicRecording", "name": "Atlas", "byArtist": {"name": "Bicep"}}]}</script>'
        )
        out = bandcamp("https://bicep.bandcamp.com/track/atlas", html)
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Atlas")
        self.assertEqual(out["kind"], "track")

    def test_jsonld_html_entities_in_values(self):
        html = (
            '<script type="application/ld+json">{"@type": "MusicAlbum", '
            '"name": "Black &amp; Blue", "byArtist": {"name": "Zayd &amp; Turk"}}</script>'
        )
        out = bandcamp("https://x.bandcamp.com/album/black-blue", html)
        self.assertEqual(out["title"], "Black & Blue")
        self.assertEqual(out["artist"], "Zayd & Turk")

    def test_byartist_list_multi_artist(self):
        html = (
            '<script type="application/ld+json">{"@type": "MusicAlbum", "name": "Split", '
            '"byArtist": [{"name": "Artist A"}, {"name": "Artist B"}]}</script>'
        )
        out = bandcamp("https://x.bandcamp.com/album/split", html)
        self.assertEqual(out["artist"], "Artist A, Artist B")

    def test_byartist_missing_falls_back_to_site_name(self):
        html = (
            '<meta property="og:site_name" content="Bicep">'
            '<script type="application/ld+json">{"@type": "MusicAlbum", "name": "Isles"}</script>'
        )
        out = bandcamp("https://bicep.bandcamp.com/album/isles", html)
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Isles")

    def test_jsonld_not_found_guard(self):
        html = (
            '<script type="application/ld+json">{"@type": "MusicAlbum", '
            '"name": "Page Not Found", "byArtist": {"name": "X"}}</script>'
        )
        self.assertIsNone(bandcamp("https://x.bandcamp.com/album/nope", html))

    def test_og_not_found_guard(self):
        html = "<meta property='og:title' content='Page Not Found'>"
        self.assertIsNone(bandcamp("https://x.bandcamp.com/album/nope", html))

    def test_uppercase_url_retries_lowercased_path(self):
        # Bandcamp 404s uppercase paths; the parser retries the lowercased URL.
        html = (
            '<script type="application/ld+json">{"@type": "MusicAlbum", '
            '"name": "Isles", "byArtist": {"name": "Bicep"}}</script>'
        )
        calls = []

        def fake_get(u):
            calls.append(u)
            return html if u.islower() else None

        with mock.patch.object(lm, "_get_text", side_effect=fake_get):
            out = lm.extract("HTTPS://BICEP.BANDCAMP.COM/ALBUM/ISLES")
        self.assertEqual(calls[-1], "https://bicep.bandcamp.com/album/isles")
        self.assertEqual(out["kind"], "album")
        self.assertEqual(out["title"], "Isles")

    def test_em_dash_og_fallback(self):
        html = "<meta property='og:title' content='Bicep — Isles'><meta property='og:site_name' content='Bicep'>"
        out = bandcamp("https://bicep.bandcamp.com/album/isles", html)
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Isles")

    def test_og_title_by_artist_fallback(self):
        html = "<meta property='og:title' content='Isles, by Bicep'>"
        out = bandcamp("https://bicep.bandcamp.com/album/isles", html)
        self.assertEqual(out["artist"], "Bicep")
        self.assertEqual(out["title"], "Isles")

    def test_tralbumdata_legacy(self):
        html = (
            "<script>var TralbumData = {\"artist\": \"Wraz.\", "
            "\"album_title\": \"Thump\"};</script>"
        )
        out = bandcamp("https://wraz.bandcamp.com/album/thump", html)
        self.assertEqual(out["artist"], "Wraz.")
        self.assertEqual(out["title"], "Thump")

    def test_tralbumdata_track_uses_current_title(self):
        html = (
            "<script>var TralbumData = {\"artist\": \"Wraz.\", "
            "\"current\": {\"title\": \"Thump\"}};</script>"
        )
        out = bandcamp("https://wraz.bandcamp.com/track/thump", html)
        self.assertEqual(out["title"], "Thump")
        self.assertEqual(out["kind"], "track")

    def test_junk_html_returns_none(self):
        self.assertIsNone(bandcamp("https://x.bandcamp.com/album/x", "<html>nothing useful"))

    def test_empty_page_returns_none(self):
        self.assertIsNone(bandcamp("https://x.bandcamp.com/album/x", ""))

    def test_extract_never_raises(self):
        with mock.patch.object(lm, "_bandcamp", side_effect=RuntimeError("boom")):
            self.assertIsNone(lm.extract("https://x.bandcamp.com/album/x"))

    def test_non_bandcamp_url_unaffected(self):
        html = "<meta property='og:title' content='Song'><meta property='og:site_name' content='Artist'>"
        with mock.patch.object(lm, "_get_text", return_value=html):
            out = lm.extract("https://example.com/song")
        self.assertEqual(out["artist"], "Artist")
        self.assertEqual(out["title"], "Song")

    def test_url_with_query_params(self):
        html = (
            '<script type="application/ld+json">{"@type": "MusicAlbum", '
            '"name": "Isles", "byArtist": {"name": "Bicep"}}</script>'
        )
        out = bandcamp("https://bicep.bandcamp.com/album/isles?from=search", html)
        self.assertEqual(out["title"], "Isles")


if __name__ == "__main__":
    unittest.main()
