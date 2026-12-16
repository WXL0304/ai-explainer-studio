import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import copy  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402

import studio as s  # noqa: E402

BOARD = json.loads((ROOT / "examples" / "storyboard.json").read_text(encoding="utf-8"))


class Studio(unittest.TestCase):
    def changed(self, edit):
        b = copy.deepcopy(BOARD)
        edit(b["scenes"][2])
        return s.check(b)

    def test_sample_is_clean_and_builds_every_version(self):
        self.assertEqual(s.check(BOARD), [])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(s.build(BOARD, d)), 6)

    def test_published_sample_matches_the_source(self):
        with tempfile.TemporaryDirectory() as d:
            for name in s.build(BOARD, d):
                self.assertEqual((Path(d) / name).read_text(encoding="utf-8"), (ROOT / "examples" / "output" / name).read_text(encoding="utf-8"))

    def test_problems_are_found(self):
        self.assertIn("too fast", self.changed(lambda x: x.update(seconds=1))[0])
        self.assertIn("missing", self.changed(lambda x: x["say"].pop("zh"))[0])
        self.assertIn("too long", self.changed(lambda x: x["title"].update(en="A very long title " * 5))[0])
        self.assertIn("not in the chart", self.changed(lambda x: x["title"].update(en="1 in, 4 out"))[0])

    def test_subtitles_follow_each_other(self):
        for lang in BOARD["languages"]:
            t = s.timeline(BOARD, lang)
            self.assertTrue(all(a[1] == b[0] for a, b in zip(t, t[1:])))
        self.assertEqual(s.stamp(3661.5), "01:01:01,500")

    def test_text_is_escaped(self):
        b = copy.deepcopy(BOARD)
        b["scenes"][0]["say"]["en"] = "<script>alert(1)</script> is shown as text"
        self.assertNotIn("<script>alert", s.page(b, "en", "16:9"))


if __name__ == "__main__":
    unittest.main()
