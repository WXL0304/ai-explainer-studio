import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import contextlib  # noqa: E402
import copy  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import tracemalloc  # noqa: E402

import folder as f  # noqa: E402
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
        self.assertIn("not in the chart: 4", self.changed(lambda x: x["title"].update(en="1 in, 4 out"))[0])
        self.assertIn("read as a minus sign", self.changed(lambda x: x["title"].update(zh="电暖器-3"))[0])

    def test_a_storyboard_that_cannot_be_drawn_is_refused(self):
        name, bars = {"en": "A", "zh": "B"}, lambda *values: {"type": "bars", "data": [[{"en": "A", "zh": "B"}, v] for v in values]}  # noqa: E731
        for message, edits in {
            "seconds must be": [{"seconds": x} for x in (-1, 0, float("inf"), float("nan"), 1e9, 10 ** 400, "3", True)],
            "bars need data": [{"visual": bars(1, x)} for x in (-3, float("nan"), "3", True)] + [{"visual": {"type": "bars", "data": x}} for x in ([], None, [["A", 1]])],
            "larger than 0": [{"visual": bars(0, 0)}],
            "steps need items": [{"visual": {"type": "steps", "items": x}} for x in ([], None, ["A"], [{"en": "A"}])],
            "orbit needs": [{"visual": {"type": "orbit", "count": x}} for x in (0, -1, 2.5, 500, None)],
            "bars, steps or orbit": [{"visual": {"type": "pie"}}],
            "must be text": [{"title": {"en": "A", "zh": "B", "fr": 5}}, {"title": {"en": 5, "zh": "B"}}, {"say": {"en": "A", "zh": 5}}],
            "text is missing": [{"title": {"en": "\u200b", "zh": "B"}}, {"say": {"en": "A plain heater.", "zh": "  "}}],
            "are needed": [{"title": "A"}, {"say": None}, {"visual": []}],
        }.items():
            for edit in edits:
                with self.subTest(edit):
                    found = self.changed(lambda x: x.update(edit))
                    self.assertEqual(len(found), 1)
                    self.assertIn(message, found[0])
        for key, bad in (("languages", []), ("languages", ["fr"]), ("languages", ["en", "en"]), ("languages", "en"), ("formats", []), ("formats", ["1:1"]), ("scenes", []), ("name", "A")):
            with self.subTest(key), tempfile.TemporaryDirectory() as d:
                self.assertEqual(len(s.check({**BOARD, key: bad})), 1)
                with self.assertRaises(ValueError):
                    s.build({**BOARD, key: bad}, d + "/out")
                self.assertFalse((Path(d) / "out").exists())
        self.assertEqual(s.check([]), ["the storyboard must be an object"])
        self.assertEqual(self.changed(lambda x: x.update(seconds=None, title=name, visual=bars(0, 2.5))), [])

    def test_chart_values_keep_every_digit(self):
        for value, text in ((1234567, "1234567"), (10 ** 12, "1000000000000"), (123456.78901234567, "123456.78901234567"), (2.50, "2.5"), (100, "100"), (.00001, "0.00001"), (3.0, "3")):
            self.assertEqual(s.shown(value), text)
        visual = {"type": "bars", "data": [[{"en": "A", "zh": "B"}, 1234567]]}
        self.assertEqual(self.changed(lambda x: x.update(visual=visual, title={"en": "1,234,567 sold", "zh": "1234567"})), [])
        for title, found in (("-1 today", ["-1"]), ("\N{MINUS SIGN}1", ["-1"]), ("2020-2025", ["2020", "2025"]), ("A4", ["4"]), ("5年-10年", ["5", "10"]), ("5°-10°", ["5", "10"]), ("方案-3", ["3"]), ("Café-3", ["3"]), ("Loss: -3 (-4)", ["-3", "-4"]), ("约-5", ["-5"]), ("从-5到3", ["-5", "3"]), ("-5到-3", ["-5", "-3"]), ("5到-3", ["5", "-3"]), ("气温-5度", ["-5"]), ('"-5"', ["-5"]), ("~-5", ["-5"]), ("约\N{MINUS SIGN}5", ["-5"]), ("3个月-6个月", ["3", "6"]), ("5€-10€", ["5", "10"]), ("第3-5步", ["3", "5"]), ("5, -3", ["5", "-3"]), ("共5，-3", ["5", "-3"]), ("降到-5", ["-5"]), ("Profit -$5", ["-5"]), ("$5", ["5"]), ("1,234.5", ["1234.5"])):
            self.assertEqual(s.numbers(title), found)
        self.assertIn("not in the chart", self.changed(lambda x: x.update(visual=visual, title={"en": "-1234567", "zh": "B"}))[0])
        self.assertIn(">1234567<", s.visual(visual, 1280, 720, "en"))

    def test_a_scene_is_long_enough_for_its_picture(self):
        steps = {"type": "steps", "items": [{"en": x, "zh": x} for x in ("Absorb", "Compress", "Release")]}
        short = lambda seconds, visual: self.changed(lambda x: x.update(seconds=seconds, visual=visual, say={"en": "Go.", "zh": "走"}, title={"en": "A", "zh": "B"}))  # noqa: E731
        self.assertIn("0.5 s is too short; the picture needs 1.8 s to appear", short(.5, steps)[0])
        self.assertEqual(short(1.8, steps), [])
        self.assertEqual(short(None, steps), [])  # without a length, the scene waits for its picture
        self.assertEqual(s.seconds({"say": {"en": "Go."}, "visual": {**steps, "items": steps["items"] * 3}}, "en"), 4.2)
        self.assertIn("too short", short(2, {"type": "orbit", "count": 24})[0])
        self.assertIn("too short", short(1, {"type": "bars", "data": [[{"en": "A", "zh": "B"}, 1]] * 2})[0])

    def test_labels_that_touch_or_are_too_small_are_refused(self):
        long = {"en": "Conventional electric resistance heater at home", "zh": "普通电阻式电暖器"}
        for visual in ({"type": "bars", "data": [[long, 1], [long, 3]]}, {"type": "steps", "items": [{"en": "Absorb " * 40, "zh": "吸热"}] * 3},
                       {"type": "steps", "items": [{"en": "A", "zh": "B"}] * 40}, {"type": "steps", "items": [{"en": "A", "zh": "B"}] * 6}):
            found = self.changed(lambda x: x.update(visual=visual, title={"en": "Title", "zh": "标题"}))
            self.assertTrue(found)
            self.assertTrue(all("labels in the picture do not fit" in f or "too short" in f for f in found) and "do not fit" in str(found), found)
        for names in (("Conventional", "Heat pump", "Hybrid"), ("Air source heat pump", "Gas heater"), ("Electricity", "Gas", "Oil", "Wood"), ("Coal", "Natural gas", "Wind", "Solar")):  # these fit when drawn
            visual = {"type": "bars", "data": [[{"en": n, "zh": "热泵"}, i + 1] for i, n in enumerate(names)]}
            self.assertEqual(self.changed(lambda x: x.update(visual=visual, title={"en": "Title", "zh": "标题"})), [])

        values = [74280012, 28550224, 22, 56.99, 42.54, 28.07]  # long numbers side by side, but at different heights
        chart = lambda values: {"type": "bars", "data": [[{"en": "A", "zh": "B"}, x] for x in values]}  # noqa: E731
        self.assertFalse(s.crowded(chart(values), "en", "16:9"))
        self.assertTrue(s.crowded(chart([74280012, 74280011] * 5), "en", "16:9"))
        self.assertTrue(s.crowded(chart([30000000, 74000000] * 3), "en", "9:16"))  # the higher bar would cover the last digit
        self.assertFalse(s.crowded(chart([3000, 7400] * 3), "en", "9:16"))

    def test_nothing_is_written_if_one_file_cannot_be(self):
        for edit in ({"title": {"en": "A \ud800", "zh": "B"}}, None):
            with tempfile.TemporaryDirectory() as d:
                board, kept, page = copy.deepcopy(BOARD), Path(d) / "kept", Path(d) / "video.en.16x9.html"
                kept.write_text("mine")
                if edit:
                    board["scenes"][2].update(edit)
                    page.write_text("old")
                else:
                    page.mkdir()
                with self.assertRaises(ValueError):
                    s.build(board, d)
                self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["kept", "video.en.16x9.html"])
                self.assertEqual(page.read_text() if edit else "old", "old")

    @unittest.skipIf(os.name == "nt", "sets a limit that Windows does not have")
    def test_a_full_disk_leaves_the_old_pages_whole(self):
        board = copy.deepcopy(BOARD)
        board["scenes"][0]["say"]["en"] = "Something else is said here."
        script = "import json, resource, signal, studio, sys\nsignal.signal(signal.SIGXFSZ, signal.SIG_IGN)\nresource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024))\nsys.argv[0] = 'studio.py'\nstudio.main()"
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            s.build(BOARD, out)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            (Path(d) / "new.json").write_text(json.dumps(board), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-c", script, d + "/new.json", str(out)], capture_output=True, text=True, cwd=ROOT)
            self.assertIn("Could not build", result.stderr)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)

    def test_line_breaks_in_a_text_do_not_look_like_a_change(self):
        board = copy.deepcopy(BOARD)
        board["scenes"][2]["say"]["en"] = "First line.\r\nSecond line."
        with tempfile.TemporaryDirectory() as d:
            s.build(board, d)
            self.assertEqual(s.outdated(board, "en", Path(d)), {})

    def test_every_fact_needs_a_source(self):
        self.assertEqual(s.sourced(BOARD), (3, 3))
        for bad in (None, {}, "ENERGY STAR", {"name": " ", "url": "https://example.com/a"}, {"name": "A report"}, {"name": 2024, "url": "https://example.com/a"}, {"name": "A report", "url": 5}, {"name": "A report", "url": "javascript:alert(1)"}):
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


def json_file(folder, board):
    path = Path(folder) / "board.json"
    path.write_text(json.dumps(board), encoding="utf-8")
    return str(path)


def mp4(comment):
    """The part of an MP4 file that holds its comment."""
    box = lambda name, data: (len(data) + 8).to_bytes(4, "big") + name + data  # noqa: E731
    data = box(b"\xa9cmt", box(b"data", b"\0\0\0\1\0\0\0\0" + comment.encode()))
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", b"\0" * 20) + box(b"udta", box(b"meta", b"\0" * 4 + box(b"ilst", data))))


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

    def test_files_are_changed_together_or_not_at_all(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            out.mkdir()
            (out / "a").write_text("old"), (out / "other").write_text("kept")
            seen = lambda: {p.name: p.read_text() for p in out.iterdir()}  # noqa: E731

            def work(n, *names):
                folder = Path(d) / f"work{n}"
                (folder / "new").mkdir(parents=True)
                for name in names:
                    (folder / "new" / name).write_text("new")
                return folder
            w = work(1, "a", "b")
            with self.assertRaises(OSError):
                f.publish([w / "new" / n for n in ("a", "b", "missing")], out, w)
            self.assertEqual(seen(), {"a": "old", "other": "kept"})

            # If even the way back fails, the earlier file is kept and the message says where.
            w, real = work(2, "a"), os.replace
            with mock.patch.object(f.os, "replace", lambda a, b: real(a, b) if Path(b).parent.name == "old" else (_ for _ in ()).throw(OSError("disk"))):
                with self.assertRaisesRegex(f.Unfinished, "a could not be put back; the earlier files are in .*old"):
                    f.publish([w / "new" / "a"], out, w)
            self.assertEqual((w / "old" / "a").read_text(), "old")
            os.replace(w / "old" / "a", out / "a")

            w = work(3, "a", "b")
            f.publish([w / "new" / n for n in "ab"], out, w)
            self.assertEqual(seen(), {"a": "new", "b": "new", "other": "kept"})

    @unittest.skipIf(os.name == "nt", "Windows cannot send itself Ctrl+C like this")
    def test_stopping_during_the_final_move_loses_nothing(self):
        # Ctrl+C right after an earlier file was moved aside, after each later move, while the hidden folder is removed, and after that.
        code = """if True:
            import os, pathlib, shutil, signal, sys
            import folder, studio
            def then_stop(real):
                def run(*a, **k):
                    result = real(*a, **k)
                    for s in (signal.SIGINT, signal.SIGTERM):
                        os.kill(os.getpid(), s)
                    return result
                return run
            studio.outdated = then_stop(studio.outdated)
            folder.os.replace, folder.shutil.rmtree = then_stop(os.replace), then_stop(shutil.rmtree)
            studio.main()"""
        with tempfile.TemporaryDirectory() as d:
            run = lambda *a: subprocess.run([sys.executable, *a, str(ROOT / "examples" / "storyboard.json"), d], cwd=ROOT, capture_output=True, text=True)  # noqa: E731
            self.assertEqual(run("studio.py").returncode, 0)
            new = {p.name: p.read_bytes() for p in Path(d).iterdir()}
            for p in Path(d).iterdir():
                p.write_text("old")
            r = run("-c", code)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual({p.name: p.read_bytes() for p in Path(d).iterdir()}, new)

    def test_an_interrupted_move_goes_back_or_keeps_the_copy(self):
        # Even if an interruption gets through at any point of the move, the earlier files come back.
        for when in range(4):
            with tempfile.TemporaryDirectory() as d:
                out, real, calls = Path(d), os.replace, []
                (out / "a").write_text("old a"), (out / "b").write_text("old b")

                def replace(a, b):
                    real(a, b)
                    calls.append(b)
                    if len(calls) == when + 1:
                        raise KeyboardInterrupt
                with mock.patch.object(f.os, "replace", replace), self.assertRaises(KeyboardInterrupt), f.workplace(out) as w:
                    (w / "a").write_text("new"), (w / "b").write_text("new")
                    f.publish([w / "a", w / "b"], out, w)
                self.assertEqual({p.name: p.read_text() for p in out.iterdir()}, {"a": "old a", "b": "old b"}, when)

    def test_a_folder_or_link_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "video.en.16x9.mp4").mkdir()
            (Path(d) / "video.en.16x9.mp4" / "KEEP.txt").write_text("mine")
            result = subprocess.run([sys.executable, str(ROOT / "render.py"), str(ROOT / "examples" / "storyboard.json"), d],
                                    capture_output=True, text=True, encoding="utf-8", env={**os.environ, "CHROME": sys.executable, "FFMPEG": sys.executable})
            self.assertEqual(result.returncode, 1)
            self.assertIn("is not a file. Move it away first", result.stderr)
            self.assertEqual([str(p.relative_to(d)) for p in Path(d).rglob("*.txt")], [os.path.join("video.en.16x9.mp4", "KEEP.txt")])

    def test_shared_subtitles_never_leave_a_video_behind(self):
        versions = {f"en.{f}": ("en", f) for f in ("16x9", "9x16")}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            r.check_subtitles(BOARD, {"en.16x9": 0}, versions, out)  # an empty folder
            (out / "video.en.9x16.mp4").write_bytes(mp4(s.mark(BOARD, "en", "9:16")))
            (out / "video.en.9x16.html").write_text(s.page(BOARD, "en", "9:16"), encoding="utf-8")
            r.check_subtitles(BOARD, {"en.16x9": 0}, versions, out)  # the same subtitles
            changed = copy.deepcopy(BOARD)
            changed["scenes"][0]["say"]["en"] = "Something else."
            with self.assertRaisesRegex(ValueError, "--only en.16x9 --only en.9x16"):
                r.check_subtitles(changed, {"en.16x9": 0}, versions, out)
            r.check_subtitles(changed, dict.fromkeys(versions, 0), versions, out)
            s.build(changed, out)  # new pages and subtitles do not make the old video new
            with self.assertRaisesRegex(ValueError, "--only en.16x9 --only en.9x16"):
                r.check_subtitles(changed, {"en.16x9": 0}, versions, out)
            (out / "video.en.9x16.mp4").write_bytes(mp4(s.mark(BOARD, "en", "9:16")) + s.mark(changed, "en", "9:16").encode())  # only the comment field counts
            self.assertEqual(s.outdated(changed, "en", out), {"en.9x16": "subtitles"})
            (out / "video.en.9x16.mp4").write_bytes(mp4(s.mark(changed, "en", "9:16")))
            self.assertEqual(s.outdated(changed, "en", out), {})
            other = copy.deepcopy(changed)
            other["scenes"][0]["title"]["en"] = "Another title"
            s.build(other, out)  # the same narration under another picture
            self.assertEqual(s.outdated(other, "en", out), {"en.9x16": "picture"})
            with contextlib.redirect_stderr(io.StringIO()) as said:
                r.check_subtitles(other, {"en.16x9": 0}, versions, out)
            self.assertIn("en.9x16 in", said.getvalue())
            s.build(changed, out)
            with open(out / "long.mp4", "wb") as long:  # a long video is not read into memory
                long.write(b"\0\0\0\1mdat" + (50_000_000).to_bytes(8, "big"))
                long.seek(50_000_000)
                long.write(mp4("far away"))
            tracemalloc.start()
            self.assertEqual(f.comment(out / "long.mp4"), "far away")
            self.assertLess(tracemalloc.get_traced_memory()[1], 1e6)
            tracemalloc.stop()
            for broken in (b"", b"old", mp4("x")[:40], b"\0\0\0\3moov", b"\0" * 4 + b"moov"):
                (out / "video.en.9x16.mp4").write_bytes(broken)
                self.assertIsNone(f.comment(out / "video.en.9x16.mp4"))
            (out / "video.en.9x16.mp4").unlink()
            r.check_subtitles(changed, {"en.16x9": 0}, versions, out)
            (out / "video.en.9x16.html").write_text(s.page(BOARD, "en", "9:16"), encoding="utf-8")
            one = subprocess.run([sys.executable, str(ROOT / "studio.py"), json_file(d, {**changed, "formats": ["16:9"]}), d], capture_output=True, text=True, encoding="utf-8")
            self.assertIn("does not make that version, so move its files away", one.stdout)
            with self.assertRaisesRegex(ValueError, "does not make that version"):  # a format that left the storyboard
                r.check_subtitles(changed, {"en.16x9": 0}, {"en.16x9": ("en", "16:9")}, out)

    def test_files_left_by_a_cut_off_render_are_mentioned_first(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".render-x" / "old").mkdir(parents=True)
            (Path(d) / ".render-x" / f.MARK).touch()
            (Path(d) / "video.en.9x16.mp4").write_bytes(mp4("other subtitles"))
            result = subprocess.run([sys.executable, str(ROOT / "render.py"), str(ROOT / "examples" / "storyboard.json"), d, "--only", "en.16x9"],
                                    capture_output=True, text=True, encoding="utf-8", env={**os.environ, "CHROME": sys.executable, "FFMPEG": sys.executable})
            self.assertIn("was made with other subtitles", result.stderr)
            self.assertRegex(result.stderr, r"The files from before it are in .*\.render-x.old")
            self.assertTrue((Path(d) / ".render-x" / "old").exists())

    def test_two_renders_cannot_write_to_one_folder(self):
        with tempfile.TemporaryDirectory() as d:
            script = "import render, sys, pathlib\nwith render.folder.alone(pathlib.Path(sys.argv[1])): print('in')"
            second = lambda folder, **env: subprocess.run([sys.executable, "-c", script, folder], capture_output=True, text=True, cwd=ROOT, env={**os.environ, **env})  # noqa: E731
            with f.alone(Path(d)):
                build = subprocess.run([sys.executable, str(ROOT / "studio.py"), str(ROOT / "examples" / "storyboard.json"), d], capture_output=True, text=True)
                self.assertIn("another render is writing", build.stderr)
                self.assertIn("another render is writing", second(d).stderr)
                self.assertIn("another render is writing", second(d, TMPDIR=str(ROOT)).stderr)  # the lock does not depend on the settings
                self.assertEqual(second(d + "/other").stdout.strip(), "in")
            self.assertEqual(second(d).stdout.strip(), "in")
            with self.assertRaises(ValueError), f.alone(Path(d) / "new"):
                raise ValueError
            self.assertFalse((Path(d) / "new").exists())

    @unittest.skipIf(os.name == "nt", "Windows locks a file in the folder")
    def test_a_folder_that_is_removed_or_replaced_while_waiting_is_not_used(self):
        import fcntl
        real = fcntl.flock
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            # One program made the folder, but another one locks it first. The first must leave the folder alone.
            other = []

            def late(handle, how):
                if not other:
                    other.append(os.open(out, os.O_RDONLY))
                    real(other[0], how)
                real(handle, how)
            with mock.patch.object(fcntl, "flock", late), self.assertRaisesRegex(OSError, "another render"), f.alone(out):
                pass
            self.assertTrue(out.exists())
            os.close(other[0])

            # The folder is replaced between opening and locking it: the lock is on the wrong folder and must not count.
            def swapped(handle, how):
                out.rename(Path(d) / "gone"), out.mkdir()
                real(handle, how)
            with mock.patch.object(fcntl, "flock", swapped), self.assertRaisesRegex(OSError, "another render"), f.alone(out):
                pass
            self.assertTrue(out.exists())

    @unittest.skipIf(os.name == "nt" or missing_program() and not os.environ.get("RENDER_TESTS"), missing_program() or "uses a shell script")
    def test_a_failed_render_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            out, broken, temp = Path(d) / "out", Path(d) / "ffmpeg", Path(d) / "temp"
            out.mkdir(), temp.mkdir()
            for name in ("mine", "left"):
                (out / f".render-{name}").mkdir()
            (out / ".render-left" / f.MARK).touch()  # what a killed render leaves; the other folder belongs to someone else
            broken.write_text("#!/bin/sh\necho broken on purpose >&2\nexit 1\n"), broken.chmod(0o755)
            for name in ("video.en.16x9.mp4", "video.en.16x9.html", "subtitles.en.srt"):
                (out / name).write_text("old")
            result = subprocess.run([sys.executable, str(ROOT / "render.py"), str(ROOT / "examples" / "storyboard.json"), str(out), "--only", "en.16x9"],
                                    capture_output=True, text=True, encoding="utf-8", env={**os.environ, "FFMPEG": str(broken), "TMPDIR": str(temp)})
            self.assertEqual(result.returncode, 1)
            self.assertIn("broken on purpose", result.stderr)
            self.assertIn("files that were in the output folder are unchanged", result.stderr)
            self.assertEqual([p.name for p in out.iterdir() if p.is_dir()], [".render-mine"])
            self.assertEqual({p.name: p.read_text() for p in out.iterdir() if p.is_file()}, dict.fromkeys(("video.en.16x9.mp4", "video.en.16x9.html", "subtitles.en.srt"), "old"))
            self.assertEqual(list(temp.iterdir()), [])  # Chrome left nothing behind

    @unittest.skipIf(os.name == "nt" or missing_program() and not os.environ.get("RENDER_TESTS"), missing_program() or "Windows has no SIGTERM")
    def test_stopping_twice_in_a_row_cleans_up(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(3):
                p = subprocess.Popen([sys.executable, str(ROOT / "render.py"), str(ROOT / "examples" / "storyboard.json"), d, "--only", "en.16x9"],
                                     stderr=subprocess.PIPE, text=True)
                limit = time.monotonic() + 60
                while not list(Path(d).rglob("*.part.mp4")) and time.monotonic() < limit:
                    time.sleep(.05)
                p.terminate(), p.terminate()  # `timeout` sends the signal twice too
                try:
                    self.assertEqual(p.communicate(timeout=30)[1].strip(), "Stopped")
                finally:
                    p.kill()
                self.assertEqual(list(Path(d).iterdir()), [])

    @unittest.skipIf(missing_program() and not os.environ.get("RENDER_TESTS"), missing_program())
    def test_video(self):
        board = copy.deepcopy(BOARD)
        for scene in board["scenes"]:
            scene["say"]["en"], scene["seconds"] = "Short.", 2
        lines = s.timeline(board, "en")
        with tempfile.TemporaryDirectory() as d, r.chrome() as page:
            html, video = Path(d) / "a.html", Path(d) / "a.mp4"
            html.write_text(s.page(board, "en", "16:9"), encoding="utf-8")
            again = lambda target: r.render(page, html, lines, (1280, 720), target, scale=.25)  # noqa: E731
            total, taken = again(video)
            self.assertEqual(total, 180)
            self.assertLess(taken, 160)
            self.assertIsNone(f.comment(video) or None)
            again(Path(d) / "b.mp4")
            r.render(page, html, lines, (1280, 720), Path(d) / "e.mp4", scale=.25, mark=s.mark(board, "en", "16:9"))
            self.assertEqual(f.comment(Path(d) / "e.mp4"), s.mark(board, "en", "16:9"))
            self.assertEqual(video.read_bytes(), (Path(d) / "b.mp4").read_bytes())

            # A frame depends on its time only, not on what was shown before; and no two moments of a movement are the same.
            photos = {}
            for t in (4.2, 0, 4.6, 4.2, .3, 0):
                page.run(f"seek({t}, {4.0 if t >= 4 else 0})")
                photos.setdefault(t, set()).add(page.photo())
            self.assertEqual([len(p) for p in photos.values()], [1] * 4)
            self.assertEqual(len(set.union(*photos.values())), 4)

            # The finished file has the right size and length, and shows the blue bars of the last scene at the end.
            raw = subprocess.run([r.find(["ffmpeg"], "FFMPEG"), "-loglevel", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            self.assertEqual(len(raw), 180 * 320 * 180 * 3)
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
            self.assertEqual(sorted(p.name for p in Path(d).glob("*.mp4")), ["a.mp4", "b.mp4", "d.mp4", "e.mp4"])

            # Labels that cover each other are found in the drawn page too, whatever the estimate in studio.py says.
            board["scenes"][2]["visual"]["data"][0][0]["en"] = board["scenes"][2]["visual"]["data"][1][0]["en"] = "Conventional electric resistance heater at home"
            board["scenes"][1]["visual"]["items"] = board["scenes"][1]["visual"]["items"][:3]
            html.write_text(s.page(board, "en", "16:9"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scene 3: labels in the picture cover each other, or a bar covers one"):
                r.load(page, html, lines, (1280, 720), subtitles=False)

            # So is a number whose end lies under the higher bar beside it. Five steps in an upright video leave room for a long subtitle.
            name = {"en": "A", "zh": "B"}
            board["scenes"][2]["visual"]["data"] = [[name, v] for v in (30000000, 74000000, 31000000, 75000000, 29000000, 76000000)]
            html.write_text(s.page(board, "en", "9:16"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "scene 3: .* or a bar covers one"):
                r.load(page, html, lines, (720, 1280), subtitles=False)
            board["scenes"][2] = {**board["scenes"][1], "visual": {"type": "steps", "items": [name] * 5}, "say": {"en": "The long subtitle of this scene needs several lines. " * 4}}
            html.write_text(s.page(board, "en", "9:16"), encoding="utf-8")
            r.load(page, html, lines, (720, 1280))


if __name__ == "__main__":
    unittest.main()
