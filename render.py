"""Turn a storyboard into MP4 videos with burned-in subtitles. Needs Chrome (or Chromium, or Edge) and FFmpeg, no Python packages.

  python render.py examples/storyboard.json out/                      every language and format
  python render.py examples/storyboard.json out/ --only en.16x9       one version; repeat --only for more
  python render.py examples/storyboard.json out/ --no-subtitles       leave the narration out, to upload the .srt file separately; sources stay

The animation is never played. Each frame is numbered, the page is set to that frame's exact time, and then it is
photographed, so a slow computer gives the same video as a fast one. Frames where nothing moves are photographed once.
The idea comes from HyperFrames (https://github.com/heygen-com/hyperframes); no code was copied.
Everything is made in a hidden folder first. The files in the output folder change together, and only after every video is finished.
Set CHROME or FFMPEG to a program path if it is not found.
"""
import argparse
import base64
import contextlib
import json
import math
import os
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import studio

MARK = "made-by-render-py"  # in every working folder, so that a cleanup never takes a folder of yours
BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge", "microsoft-edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]

# In a video there are no buttons, and the subtitle sits over the free lower part of the picture.
STYLE = """main { max-width: none; } div { display: none; } body { overflow: hidden; }
p { position: fixed; left: 5%; right: 5%; bottom: 3%; min-height: 0; padding: 0; font-size: 30px; line-height: 1.35; overflow-wrap: anywhere; }
p small { font-size: 18px; } p a { text-decoration: none; }"""
SOURCE_ONLY = "p { font-size: 0 !important; }"

# Runs in the page after studio.py's own script, and uses its `time`, `playing`, `scenes`, `lines` and `draw`.
SETUP = """async (style) => {
  playing = false;
  document.head.append(Object.assign(document.createElement("style"), { textContent: style }));
  await document.fonts.ready;
  const painted = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  let still = [];
  // Shows the scene of time t with its movement at `seconds`, and returns how long it moves in all. The positions are written as plain styles, because
  // Chrome draws the edges of a running or paused animation a little differently from one time to the next.
  const show = (t, seconds) => {
    for (const e of still) e.style.animationName = e.style.transform = e.style.opacity = "";
    time = t; draw();
    const all = document.getAnimations();
    for (const a of all) { a.pause(); a.currentTime = seconds * 1000; }
    still = all.map((a) => a.effect.target);
    const looks = still.map((e) => [getComputedStyle(e).transform, getComputedStyle(e).opacity]);
    const moves = Math.max(0, ...all.map((a) => a.effect.getComputedTiming().endTime / 1000));
    still.forEach((e, i) => { e.style.animationName = "none"; [e.style.transform, e.style.opacity] = looks[i]; });
    return moves;
  };
  // Without the wait, a busy computer photographs the frame before this one.
  window.seek = async (t, start) => { show(t, t - start); await painted(); };
  // Looks at a scene in its final state and shrinks a long subtitle until it is clear of the picture.
  // Returns how long the scene moves, or what does not fit.
  window.prepare = (start) => {
    const moves = show(start, 0);
    show(start, moves);  // not start + moves: a short scene can end before its movement does
    const picture = scenes.find((s) => !s.hasAttribute("hidden")), line = lines.find((p) => !p.hidden);
    const boxes = [...picture.querySelectorAll("text, rect, circle")].map((e) => e.getBoundingClientRect());
    if (boxes.some((b) => b.bottom > innerHeight || b.top < 0 || b.left < 0 || b.right > innerWidth)) return "picture";
    const words = [...picture.querySelectorAll("text")].map((e) => e.getBoundingClientRect());
    if (words.some((a, i) => words.some((b, j) => j > i && a.left < b.right && b.left < a.right && a.top < b.bottom - 2 && b.top < a.bottom - 2))) return "labels";
    for (let size = 30; size >= 22; size -= 1) {
      line.style.fontSize = size + "px";
      if (line.getBoundingClientRect().top >= Math.max(...boxes.map((b) => b.bottom)) + 4) return moves;
    }
    return "text";
  };
}"""


def find(names, variable):
    for name in [os.environ[variable]] if os.environ.get(variable) else names:
        if path := shutil.which(name):
            return path
    raise ValueError(f"{names[0]} was not found. Install it, or set {variable} to its path")


class Page:
    """One Chrome tab, driven through its debugging protocol over a minimal WebSocket client (RFC 6455)."""

    def __init__(self, url):
        host, port = url.split("/")[2].split(":")
        self.n, self.sock = 0, socket.create_connection((host, int(port)), timeout=60)
        self.file = self.sock.makefile("rb")
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(f"GET /{url.split('/', 3)[3]} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        if b" 101 " not in self.file.readline():
            raise OSError("Chrome refused the connection")
        while self.file.readline().strip():
            pass

    def close(self):
        self.file.close()
        self.sock.close()

    def send(self, data, kind=1):
        size, mask = len(data), os.urandom(4)
        head = bytes([0x80 | kind]) + (bytes([0x80 | size]) if size < 126 else struct.pack("!BH", 0xFE, size) if size < 65536 else struct.pack("!BQ", 0xFF, size))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def read(self, size):
        data = self.file.read(size)
        if len(data) < size:
            raise OSError("Chrome closed the connection")
        return data

    def receive(self):
        """The next whole text message."""
        text = b""
        while True:
            first, size = self.read(2)
            size &= 0x7F
            if size > 125:
                size = int.from_bytes(self.read(2 if size == 126 else 8), "big")
            data, kind = self.read(size), first & 0x0F
            if kind == 8:
                raise OSError("Chrome closed the connection")
            if kind == 9:
                self.send(data, 10)
            elif kind in (0, 1):
                text += data
                if first & 0x80:
                    return json.loads(text)

    def call(self, method, **params):
        self.n += 1
        self.send(json.dumps({"id": self.n, "method": method, "params": params}).encode())
        while (answer := self.receive()).get("id") != self.n:
            pass
        if "error" in answer:
            raise OSError(f"Chrome: {answer['error']['message']}")
        return answer["result"]

    def run(self, script):
        answer = self.call("Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in answer:
            raise OSError(f"the page reported an error: {answer['exceptionDetails'].get('exception', {}).get('description', 'unknown')}")
        return answer["result"].get("value")

    def photo(self):
        return base64.b64decode(self.call("Page.captureScreenshot", format="png")["data"])


@contextlib.contextmanager
def chrome():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        command = [find(BROWSERS, "CHROME"), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
                   "--disable-background-networking", "--disable-component-update", "--disable-sync",
                   "--hide-scrollbars", "--disable-lcd-text", "--font-render-hinting=none", "--force-color-profile=srgb"]
        if getattr(os, "geteuid", lambda: 1)() == 0:
            command.append("--no-sandbox")  # Chrome refuses to start as root with its sandbox, for example in a container
        process = subprocess.Popen([*command, "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env={**os.environ, "TMPDIR": profile, "TMP": profile, "TEMP": profile})  # what Chrome leaves behind goes too
        try:
            ready, limit = Path(profile) / "DevToolsActivePort", time.monotonic() + 30
            while not (ready.exists() and ready.read_text().count("\n")):
                if process.poll() is not None or time.monotonic() > limit:
                    raise OSError("Chrome did not start")
                time.sleep(.05)
            local = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy
            with local.open(f"http://127.0.0.1:{ready.read_text().split()[0]}/json/list", timeout=30) as r:
                url = next(t["webSocketDebuggerUrl"] for t in json.load(r) if t["type"] == "page")
            with contextlib.closing(Page(url)) as page:
                try:
                    yield page
                finally:
                    with contextlib.suppress(OSError):
                        page.send(b'{"id": 0, "method": "Browser.close"}')
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        process.wait(5)
        finally:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def frames(lines, fps):
    """(time, start of its scene) for every frame. Times come from the frame number, never from a clock."""
    for n in range(math.ceil(round(lines[-1][1] * fps, 6))):
        t = n / fps
        yield t, next(a for a, b, _ in lines if t < b)


def load(page, html, lines, size, scale=1.5, subtitles=True):
    """Open one version and check that its text and pictures fit. Returns how long each scene moves, by its start time."""
    page.call("Emulation.setDeviceMetricsOverride", width=size[0], height=size[1], deviceScaleFactor=scale, mobile=False)
    page.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}])
    page.call("Page.navigate", url=Path(html).resolve().as_uri())
    limit = time.monotonic() + 30
    while not page.run("document.readyState === 'complete' && typeof scenes !== 'undefined' && !window.seek"):  # not the page before
        if time.monotonic() > limit:
            raise OSError("the page did not load")
        time.sleep(.02)
    page.run(f"({SETUP})({json.dumps(STYLE + ('' if subtitles else SOURCE_ONLY))})")
    moving = {}
    for n, (start, _, _) in enumerate(lines, 1):
        moving[start] = page.run(f"prepare({start})")
        where = f"{Path(html).stem} scene {n}"
        if moving[start] == "picture":
            raise ValueError(f"{where}: the picture is larger than the frame. Use fewer or shorter items")
        if moving[start] == "labels":
            raise ValueError(f"{where}: labels in the picture cover each other. Use fewer or shorter ones")
        if moving[start] == "text":
            raise ValueError(f"{where}: the subtitle does not fit under the picture. Shorten it, use fewer items, or use --no-subtitles" if subtitles
                             else f"{where}: the picture leaves no room for the source. Use fewer items")
    return moving


def render(page, html, lines, size, target, fps=30, scale=1.5, subtitles=True):
    """Write one MP4. Returns (frames in the video, frames photographed)."""
    moving = load(page, html, lines, size, scale, subtitles)
    part = target.with_name(f".{target.stem}.{secrets.token_hex(4)}.part.mp4")  # never shared with another render
    command = [find(["ffmpeg"], "FFMPEG"), "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", str(fps), "-i", "-",
               "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-crf", "18",
               "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", str(part)]
    total = taken = 0
    try:
        with tempfile.TemporaryFile() as log:
            encoder = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log)
            try:
                shown = None
                for t, start in frames(lines, fps):
                    now = min(t, start + moving[start]), start  # after its last movement a scene looks the same
                    if now != shown:
                        page.run(f"seek({now[0]}, {start})")
                        photo, taken, shown = page.photo(), taken + 1, now
                    encoder.stdin.write(photo)
                    total += 1
                encoder.stdin.close()
            except BrokenPipeError:
                pass  # FFmpeg stopped early; its message follows
            except BaseException:
                encoder.kill()
                raise
            finally:
                with contextlib.suppress(OSError):
                    encoder.stdin.close()  # FFmpeg waits for as long as this is open
                failed = encoder.wait()
            if failed:
                log.seek(0)
                raise OSError(f"FFmpeg failed: {log.read().decode(errors='replace').strip()[-300:] or 'no message was given'}")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    return total, taken


@contextlib.contextmanager
def alone(out):
    """Only one render at a time may write to a folder. The system ends the lock with the program, however that ends."""
    made = not out.exists()
    out.mkdir(parents=True, exist_ok=True)
    windows = os.name == "nt"  # it cannot lock a folder, so there a small file in it is locked
    handle = os.open(out / ".render.lock", os.O_CREAT | os.O_RDWR) if windows else os.open(out, os.O_RDONLY)
    try:
        try:
            if windows:
                import msvcrt
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise OSError(f"another render is writing to {out}. Wait for it, or choose another folder") from e
        yield
        made = False
    finally:
        os.close(handle)
        if made:
            with contextlib.suppress(OSError):
                out.rmdir()  # only if it is still empty


def replaceable(names, out):
    """A finished file may take the place of a file, never of a folder or a link."""
    for name in names:
        path = out / name
        if path.is_symlink() or path.exists() and not path.is_file():
            raise ValueError(f"{path} is not a file. Move it away first")


class Unfinished(OSError):
    """Files could not be put back. The message says where they are."""


def publish(made, out, work):
    """Move finished files to the output folder. If one cannot be moved, the files that were there come back."""
    replaceable([file.name for file in made], out)
    old = work / "old"
    old.mkdir()
    done = []
    try:
        for file in made:
            target = out / file.name
            if target.exists():
                os.replace(target, old / file.name)
            done.append(file.name)
            os.replace(file, target)
    except BaseException as first:
        lost = []
        for name in done:
            try:
                if (old / name).exists():
                    os.replace(old / name, out / name)
                else:
                    (out / name).unlink(missing_ok=True)
            except OSError:
                lost.append(name)
        if lost:
            raise Unfinished(f"{first}. {', '.join(lost)} could not be put back; the earlier files are in {old}") from first
        raise


def check_subtitles(board, jobs, versions, out):
    """Both formats of a language share one subtitle file. It may not change while a video beside it stays as it was."""
    for lang in dict.fromkeys(versions[name][0] for name in jobs):
        file = out / f"subtitles.{lang}.srt"
        others = [n for n in (f"{lang}.{fmt.replace(':', 'x')}" for fmt in studio.SIZES) if n not in jobs and any((out / f"video.{n}.{kind}").exists() for kind in ("mp4", "html"))]
        if others and not (file.is_file() and file.read_bytes() == studio.srt(board, lang).encode()):
            if gone := [n for n in others if n not in versions]:
                raise ValueError(f"the subtitles in {lang} changed, so {', '.join(gone)} in {out} would no longer match them, and this storyboard "
                                 "does not make that version. Move its files away, or use another folder")
            raise ValueError(f"the subtitles in {lang} changed, so {', '.join(others)} in {out} would no longer match them. "
                             f"Render these too: {' '.join('--only ' + n for n in (*jobs, *others))}")


def make(page, board, jobs, new, subtitles):
    """Every page, subtitle and video, in a folder of their own."""
    studio.build(board, new)
    for name, (lines, size) in jobs.items():  # every version is checked before the first long render
        load(page, new / f"video.{name}.html", lines, size, subtitles=subtitles)
    for name, (lines, size) in jobs.items():
        target, begun = new / f"video.{name}.mp4", time.monotonic()
        total, taken = render(page, new / f"video.{name}.html", lines, size, target, subtitles=subtitles)
        print(f"{target.name}: {total / 30:.1f} s, {total} frames ({taken} photographed), made in {time.monotonic() - begun:.0f} s", flush=True)


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("storyboard")
    ap.add_argument("out")
    ap.add_argument("--only", action="append", metavar="LANGUAGE.FORMAT", help="for example en.16x9 or zh.9x16")
    ap.add_argument("--no-subtitles", action="store_true")
    a = ap.parse_args(argv)
    stops = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    stops = [s for s in stops if signal.getsignal(s) != signal.SIG_IGN]  # nohup asks to go on after SIGHUP

    def stop(*_):
        for s in stops:
            signal.signal(s, signal.SIG_IGN)  # a second signal must not interrupt the cleaning up
        sys.exit("Stopped")
    for s in stops:
        signal.signal(s, stop)
    try:
        try:
            board = json.loads(Path(a.storyboard).read_text(encoding="utf-8"))
            if problems := studio.check(board):
                raise ValueError("fix the storyboard first:\n  " + "\n  ".join(problems))
            versions = {f"{lang}.{fmt.replace(':', 'x')}": (lang, fmt) for lang in board["languages"] for fmt in board["formats"]}
            if unknown := set(a.only or []) - set(versions):
                raise ValueError(f"{', '.join(sorted(unknown))} is not in this storyboard. Choose from {', '.join(versions)}")
            find(BROWSERS, "CHROME"), find(["ffmpeg"], "FFMPEG")
            jobs = {name: (studio.timeline(board, versions[name][0]), studio.SIZES[versions[name][1]]) for name in dict.fromkeys(a.only or versions)}
        except (TypeError, AttributeError, KeyError, ArithmeticError, RecursionError) as e:
            raise ValueError(f"the storyboard is not in the expected form ({type(e).__name__}: {e})") from e
        out = Path(a.out).resolve()
        if out.exists() and not out.is_dir():
            raise ValueError(f"{out} is not a folder")
        made = [f"subtitles.{lang}.srt" for lang in dict.fromkeys(versions[name][0] for name in jobs)]
        made += [f"video.{name}.{kind}" for name in jobs for kind in ("html", "mp4")]
        with alone(out):
            replaceable(made, out)
            check_subtitles(board, jobs, versions, out)
            for left in out.glob(".render-*"):  # from a render that was killed; no other one is running now
                if (left / MARK).is_file() and not left.is_symlink() and not (left / "old").exists():
                    shutil.rmtree(left, ignore_errors=True)
            work = Path(tempfile.mkdtemp(prefix=".render-", dir=out))  # on the same disk, so that finished files are moved and not copied
            keep = False
            (work / MARK).touch()
            try:
                with chrome() as page:
                    make(page, board, jobs, work / "new", not a.no_subtitles)
                for s in (*stops, signal.SIGINT):
                    signal.signal(s, signal.SIG_IGN)  # from here it takes a moment, and stopping halfway would mix old and new files
                publish([work / "new" / name for name in made], out, work)
            except Unfinished:
                keep = True
                raise
            finally:
                if not keep:
                    shutil.rmtree(work, ignore_errors=True)
    except KeyboardInterrupt:
        sys.exit("Stopped")
    except Unfinished as e:
        sys.exit(f"The output folder is incomplete: {e}")
    except (OSError, ValueError) as e:
        sys.exit(f"Could not render: {e}\nThe files that were in the output folder are unchanged.")
    print(f"{len(made)} files are ready in {a.out}")


if __name__ == "__main__":
    main()
