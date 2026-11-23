import importlib.util
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "vps-music" / "music-tag-fix"
loader = SourceFileLoader("music_tag_fix", str(SCRIPT))
spec = importlib.util.spec_from_loader("music_tag_fix", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)


class TagFixTests(unittest.TestCase):
    def test_parses_artist_and_title_with_track_number(self):
        self.assertEqual(
            mod._from_filename(Path("01. Artist One - Alpha Test.mp3")),
            ("Artist One", "Alpha Test"),
        )

    def test_parses_title_without_artist(self):
        self.assertEqual(
            mod._from_filename(Path("Just A Title.flac")),
            ("", "Just A Title"),
        )

    def test_fills_missing_tags_preserving_existing_ones(self):
        path = Path("03. Fancy Artist - Fancy Song.flac")
        with mock.patch.object(mod, "_probe", return_value={"title": "Fancy Song"}):
            tags = mod._tags(path)
        self.assertEqual(tags["title"], "Fancy Song")
        self.assertEqual(tags["artist"], "Fancy Artist")


if __name__ == "__main__":
    unittest.main()
