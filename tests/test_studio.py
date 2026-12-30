import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import contextlib  # noqa: E402
import copy  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

import render as r  # noqa: E402
import studio as s  # noqa: E402

BOARD = json.loads((ROOT / "examples" / "storyboard.json").read_text(encoding="utf-8"))


def missing_program():
    try:
        r.find(r.BROWSERS, "CHROME"), r.find(["ffmpeg"], "FFMPEG")
    except ValueError as e:
        return str(e)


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

    def test_every_fact_needs_a_source(self):
        self.assertEqual(s.sourced(BOARD), (3, 3))
        for bad in (None, {}, "ENERGY STAR", {"name": " ", "url": "https://example.com/a"}, {"name": "A report"}, {"name": "A report", "url": "javascript:alert(1)"}):
            found = self.changed(lambda x: x.update(source=bad))
            self.assertEqual(len(found), 1, bad)
            self.assertIn("scene 3: a fact needs a source", found[0])
        b = copy.deepcopy(BOARD)
        del b["scenes"][0]["source"]
        self.assertEqual(s.sourced(b), (2, 3))
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            s.build(b, d)

    def test_a_scene_without_facts_can_say_so(self):
        b = copy.deepcopy(BOARD)
        del b["scenes"][0]["source"]
        b["scenes"][0]["no_fact"] = True
        self.assertEqual((s.check(b), s.sourced(b)), ([], (2, 2)))
        b["scenes"][0]["no_fact"] = "yes"
        self.assertEqual(len(s.check(b)), 1)

    def test_subtitles_follow_each_other(self):
        for lang in BOARD["languages"]:
            t = s.timeline(BOARD, lang)
            self.assertTrue(all(a[1] == b[0] for a, b in zip(t, t[1:])))
        self.assertEqual(s.stamp(3661.5), "01:01:01,500")

    def test_text_is_escaped(self):
        b = copy.deepcopy(BOARD)
        b["scenes"][0]["say"]["en"] = "<script>alert(1)</script> is shown as text"
        self.assertNotIn("<script>alert", s.page(b, "en", "16:9"))


class Render(unittest.TestCase):
    def test_every_frame_falls_in_its_scene(self):
        for lang in BOARD["languages"]:
            lines = s.timeline(BOARD, lang)
            made = list(r.frames(lines, 30))
            self.assertAlmostEqual(len(made) / 30, lines[-1][1], delta=1 / 30)
            self.assertEqual([t for t, _ in made], [n / 30 for n in range(len(made))])
            self.assertEqual({start for _, start in made}, {a for a, _, _ in lines})
            self.assertTrue(all(start <= t for t, start in made))

    def test_messages_from_chrome_are_put_together(self):
        ours, theirs = socket.socketpair()
        page = r.Page.__new__(r.Page)
        page.n, page.sock, page.file = 0, ours, ours.makefile("rb")
        text = b'{"id": 1, "result": {"data": "' + b"x" * 300 + b'"}}'
        ping, begin, end = b"\x89\x02hi", b"\x01\x05" + text[:5], b"\x80\x7e" + (len(text) - 5).to_bytes(2, "big") + text[5:]
        with contextlib.closing(theirs), contextlib.closing(page):
            theirs.sendall(ping + begin + end + b"\x88\x00")
            self.assertEqual(len(page.call("Any.method")["data"]), 300)
            with self.assertRaisesRegex(OSError, "closed the connection"):
                page.receive()

    def test_wrong_requests_stop_before_any_file_is_written(self):
        with tempfile.TemporaryDirectory() as d:
            run = lambda env, *a: subprocess.run([sys.executable, str(ROOT / "render.py"), str(ROOT / "examples" / "storyboard.json"), d + "/out", *a],  # noqa: E731
                                                 capture_output=True, text=True, encoding="utf-8", env={**os.environ, **env})
            for env, args, message in (({}, ["--only", "fr.1x1"], "Choose from en.16x9"), ({"CHROME": "no-such-program"}, [], "set CHROME")):
                result = run(env, *args)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
            for content in ("[]", '{"languages": ["en"], "formats": ["16:9"], "scenes": []}',
                            json.dumps({**BOARD, "scenes": [{**BOARD["scenes"][0], "seconds": float("inf")}]})):
                (Path(d) / "bad.json").write_text(content, encoding="utf-8")
                result = subprocess.run([sys.executable, str(ROOT / "render.py"), d + "/bad.json", d + "/out"], capture_output=True, text=True, encoding="utf-8")
                self.assertRegex(result.stderr, "^Could not render: ")
            self.assertFalse((Path(d) / "out").exists())

    @unittest.skipIf(os.name == "nt" or missing_program() and not os.environ.get("RENDER_TESTS"), missing_program() or "Windows has no SIGTERM")
    def test_stopping_twice_in_a_row_cleans_up(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(3):
                p = subprocess.Popen([sys.executable, str(ROOT / "render.py"), str(ROOT / "examples" / "storyboard.json"), d, "--only", "en.16x9"],
                                     stderr=subprocess.PIPE, text=True)
                limit = time.monotonic() + 60
                while not list(Path(d).glob("*.part.mp4")) and time.monotonic() < limit:
                    time.sleep(.05)
                p.terminate(), p.terminate()  # `timeout` sends the signal twice too
                try:
                    self.assertEqual(p.communicate(timeout=30)[1].strip(), "Stopped")
                finally:
                    p.kill()
                self.assertEqual(list(Path(d).glob("*.mp4")), [])

    @unittest.skipIf(missing_program() and not os.environ.get("RENDER_TESTS"), missing_program())
    def test_video(self):
        board = copy.deepcopy(BOARD)
        for scene in board["scenes"]:
            scene["say"]["en"], scene["seconds"] = "Short.", 1.5
        lines = s.timeline(board, "en")
        with tempfile.TemporaryDirectory() as d, r.chrome() as page:
            html, video = Path(d) / "a.html", Path(d) / "a.mp4"
            html.write_text(s.page(board, "en", "16:9"), encoding="utf-8")
            again = lambda target: r.render(page, html, lines, (1280, 720), target, scale=.25)  # noqa: E731
            total, taken = again(video)
            self.assertEqual(total, 135)
            self.assertLess(taken, 125)
            again(Path(d) / "b.mp4")
            self.assertEqual(video.read_bytes(), (Path(d) / "b.mp4").read_bytes())

            # A frame depends on its time only, not on what was shown before; and no two moments of a movement are the same.
            photos = {}
            for t in (3.2, 0, 3.6, 3.2, .3, 0):
                page.run(f"seek({t}, {3.0 if t >= 3 else 0})")
                photos.setdefault(t, set()).add(page.photo())
            self.assertEqual([len(p) for p in photos.values()], [1] * 4)
            self.assertEqual(len(set.union(*photos.values())), 4)

            # The finished file has the right size and length, and shows the blue bars of the last scene at the end.
            raw = subprocess.run([r.find(["ffmpeg"], "FFMPEG"), "-loglevel", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            self.assertEqual(len(raw), 135 * 320 * 180 * 3)
            last = raw[-320 * 180 * 3:]
            blue = sum(last[i + 2] > 200 and last[i] < 90 for i in range(0, len(last), 3))
            self.assertGreater(blue, 3000)

            # A subtitle that would cover the picture stops the build and leaves no file.
            board["scenes"][2]["say"]["en"] = "Far too long for the free space. " * 20
            html.write_text(s.page(board, "en", "16:9"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scene 3: the subtitle does not fit"):
                again(Path(d) / "c.mp4")
            r.render(page, html, lines, (1280, 720), Path(d) / "d.mp4", scale=.25, subtitles=False)
            board["scenes"][2]["say"]["en"] = "See https://example.org/" + "averylongpathsegment" * 4
            html.write_text(s.page(board, "en", "9:16"), encoding="utf-8")
            r.load(page, html, lines, (720, 1280))
            self.assertTrue(page.run("lines.every((p) => p.scrollWidth <= p.clientWidth + 1)"))
            board["scenes"][1]["visual"]["items"] *= 3
            html.write_text(s.page(board, "en", "9:16"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scene 2: the picture is larger"):
                r.load(page, html, lines, (720, 1280), subtitles=False)
            self.assertEqual(sorted(p.name for p in Path(d).glob("*.mp4")), ["a.mp4", "b.mp4", "d.mp4"])


if __name__ == "__main__":
    unittest.main()
