import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import playlist_converter as pc  # noqa: E402


def track(title="Song", artist="Artist", duration=200, **kwargs):
    return pc.Track(
        position=kwargs.pop("position", 1),
        title=title,
        artist=artist,
        duration=duration,
        **kwargs,
    )


def hit(title, artist="Artist", track_id="1", duration=200, isrc=""):
    return {
        "source": "qobuz",
        "id": track_id,
        "title": title,
        "artist": artist,
        "duration": duration,
        "isrc": isrc,
        "album": "Album",
    }


class UrlDetectionTests(unittest.TestCase):
    def test_detects_supported_playlist_sources(self):
        cases = {
            "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M": "spotify",
            "https://music.apple.com/us/playlist/indie-forever/pl.e4fbdc416e8a4f668472a1c3615fd9d8": "apple",
            "https://soundcloud.com/thechainsmokers/sets/originals-1": "soundcloud",
            "https://typelessrecords.bandcamp.com/album/supercharger": "bandcamp",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(pc.detect(url)["source"], expected)

    def test_rejects_single_track_links(self):
        self.assertIsNone(pc.detect("https://open.spotify.com/track/abc"))
        self.assertIsNone(pc.detect("https://tidal.com/browse/track/1"))


class VersionMatchingTests(unittest.TestCase):
    def test_named_remix_is_not_replaced_by_original(self):
        self.assertIsNotNone(
            pc._version_conflict("Song (Four Tet Remix)", "Song")
        )
        self.assertIsNotNone(
            pc._version_conflict("Song (Four Tet Remix)", "Song (Other Remix)")
        )

    def test_same_remix_survives_punctuation_changes(self):
        self.assertIsNone(
            pc._version_conflict("Song - Four Tet Remix", "Song (Four Tet Remix)")
        )

    def test_radio_edit_is_distinct_from_album_version(self):
        self.assertIsNotNone(
            pc._version_conflict("Song - Radio Edit", "Song")
        )


class CandidateSelectionTests(unittest.TestCase):
    def test_confident_match_does_not_call_musicbrainz(self):
        with mock.patch.object(pc, "_musicbrainz_isrc") as mb:
            result = pc._pick_qobuz(track(), [hit("Song")])
        self.assertEqual(result["status"], "matched")
        mb.assert_not_called()

    def test_low_confidence_uses_isrc_fallback(self):
        with mock.patch.object(pc, "_musicbrainz_isrc", return_value=("USABC1234567", "MB")):
            result = pc._pick_qobuz(
                track(),
                [hit("Song", duration=230, isrc="USABC1234567")],
            )
        self.assertEqual(result["status"], "matched")
        self.assertIn("ISRC", result["reason"])

    def test_isrc_mismatch_does_not_offer_wrong_candidate(self):
        with mock.patch.object(pc, "_musicbrainz_isrc", return_value=("USABC1234567", "MB")):
            result = pc._pick_qobuz(
                track(),
                [hit("Song", duration=230, isrc="USOTHER9999")],
            )
        self.assertEqual(result["status"], "missing")

    def test_uncertain_returns_up_to_four_labelled_candidates(self):
        hits = [hit(f"Song {i}", track_id=str(i), duration=230) for i in range(5)]
        with mock.patch.object(pc, "_musicbrainz_isrc", return_value=("", "")):
            result = pc._pick_qobuz(track(), hits)
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(len(result["candidates"]), 4)
        self.assertTrue(all(item["title"].startswith("Song") for item in result["candidates"]))

    def test_one_matcher_failure_does_not_abort_playlist(self):
        playlist = pc.Playlist(source="spotify", kind="playlist", title="Mix", url="u")
        good = track("Good", position=1)
        bad = track("Bad", position=2)
        playlist.tracks = [good, bad]

        def pick(track_obj, hits, service):
            if track_obj.title == "Bad":
                raise RuntimeError("matcher blew up")
            return {"status": "missing"}

        with mock.patch.object(pc, "DEEZER_LOSSLESS_READY", False),              mock.patch.object(pc, "_cache_get", return_value=None),              mock.patch.object(pc, "_cache_put"),              mock.patch.object(pc, "_search_with_fallback", return_value=[]),              mock.patch.object(pc, "_tidal_search", return_value=[]),              mock.patch.object(pc, "_pick_service", side_effect=pick):
            pc.match_tracks(playlist)
        self.assertEqual(good.match_status, "missing")
        self.assertEqual(bad.match_status, "missing")
        self.assertEqual(bad.match_reason, "matcher error")

    def test_deezer_search_skipped_without_premium(self):
        playlist = pc.Playlist(source="spotify", kind="playlist", title="Mix", url="u")
        playlist.tracks = [track()]
        with mock.patch.object(pc, "DEEZER_LOSSLESS_READY", False),              mock.patch.object(pc, "_cache_get", return_value=None),              mock.patch.object(pc, "_cache_put"),              mock.patch.object(pc.track_resolver, "qobuz_search", return_value=[]),              mock.patch.object(pc, "_tidal_search", return_value=[]),              mock.patch.object(pc.track_resolver, "deezer_search") as deezer:
            pc.match_tracks(playlist)
        deezer.assert_not_called()
        self.assertEqual(playlist.tracks[0].match_status, "missing")

    def test_user_choice_promotes_tidal_candidate(self):
        playlist = pc.Playlist(source="spotify", kind="playlist", title="Mix", url="u")
        track_obj = track(position=3, match_status="uncertain")
        track_obj.candidates = [
            {
                "service": "tidal",
                "id": "431602376",
                "url": "https://tidal.com/browse/track/431602376",
                "score": 0.75,
            }
        ]
        playlist.tracks = [track_obj]
        chosen = pc.apply_choice(playlist, 3, 0)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.match_status, "matched")
        self.assertEqual(chosen.target_service, "tidal")
        self.assertEqual(chosen.qobuz_id, "")
        self.assertIn(track_obj, pc.matched_tracks(playlist))

    def test_user_choice_promotes_uncertain_track(self):
        playlist = pc.Playlist(source="spotify", kind="playlist", title="Mix", url="u")
        track_obj = track(position=2, match_status="uncertain")
        track_obj.candidates = [
            {"service": "qobuz", "id": "44", "url": "https://play.qobuz.com/track/44", "score": 0.8}
        ]
        playlist.tracks = [track_obj]
        chosen = pc.apply_choice(playlist, 2, 0)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.match_status, "matched")
        self.assertEqual(chosen.qobuz_id, "44")
        self.assertEqual(chosen.target_service, "qobuz")
        self.assertEqual(pc.matched_tracks(playlist), [track_obj])


if __name__ == "__main__":
    unittest.main()
