"""Turn a storyboard into MP4 videos with burned-in subtitles. Needs Chrome (or Chromium, or Edge) and FFmpeg, no Python packages.

  python render.py examples/storyboard.json out/                      every language and format
  python render.py examples/storyboard.json out/ --only en.16x9       one version; repeat --only for more
  python render.py examples/storyboard.json out/ --no-subtitles       leave the narration out, to upload the .srt file separately; sources stay

The animation is never played. Each frame is numbered, the page is set to that frame's exact time, and then it is
photographed, so a slow computer gives the same video as a fast one. Frames where nothing moves are photographed once.
The idea comes from HyperFrames (https://github.com/heygen-com/hyperframes); no code was copied.
Set CHROME or FFMPEG to a program path if it is not found.
"""
import argparse
import base64
import contextlib
import json
import math
import os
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
        process = subprocess.Popen([*command, "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
                yield page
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
        if moving[start] == "text":
            raise ValueError(f"{where}: the subtitle does not fit under the picture. Shorten it, use fewer items, or use --no-subtitles" if subtitles
                             else f"{where}: the picture leaves no room for the source. Use fewer items")
    return moving


def render(page, html, lines, size, target, fps=30, scale=1.5, subtitles=True):
    """Write one MP4. Returns (frames in the video, frames photographed)."""
    moving = load(page, html, lines, size, scale, subtitles)
    part = target.with_suffix(".part.mp4")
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


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("storyboard")
    ap.add_argument("out")
    ap.add_argument("--only", action="append", metavar="LANGUAGE.FORMAT", help="for example en.16x9 or zh.9x16")
    ap.add_argument("--no-subtitles", action="store_true")
    a = ap.parse_args(argv)
    stops = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]

    def stop(*_):
        for s in stops:
            signal.signal(s, signal.SIG_IGN)  # a second signal must not interrupt the cleaning up
        sys.exit("Stopped")
    for s in stops:
        signal.signal(s, stop)
    started = False
    try:
        try:
            board = json.loads(Path(a.storyboard).read_text(encoding="utf-8"))
            versions = {f"{lang}.{fmt.replace(':', 'x')}": (lang, fmt) for lang in board["languages"] for fmt in board["formats"]}
            if unknown := set(a.only or []) - set(versions):
                raise ValueError(f"{', '.join(sorted(unknown))} is not in this storyboard. Choose from {', '.join(versions)}")
            if not board["scenes"]:
                raise ValueError("the storyboard has no scenes")
            if problems := studio.check(board):
                raise ValueError("fix the storyboard first:\n  " + "\n  ".join(problems))
            find(BROWSERS, "CHROME"), find(["ffmpeg"], "FFMPEG")
            jobs = {name: (studio.timeline(board, versions[name][0]), studio.SIZES[versions[name][1]]) for name in dict.fromkeys(a.only or versions)}
            draft = tempfile.TemporaryDirectory()
            studio.build(board, draft.name)
        except (TypeError, AttributeError, KeyError, ArithmeticError) as e:
            raise ValueError(f"the storyboard is not in the expected form ({type(e).__name__}: {e})") from e
        with draft, chrome() as page:
            for name, (lines, size) in jobs.items():  # every version is checked before anything in the output folder changes
                load(page, Path(draft.name) / f"video.{name}.html", lines, size, subtitles=not a.no_subtitles)
            started = True
            studio.build(board, a.out)
            for name, (lines, size) in jobs.items():
                target, begun = Path(a.out) / f"video.{name}.mp4", time.monotonic()
                total, taken = render(page, Path(a.out) / f"video.{name}.html", lines, size, target, subtitles=not a.no_subtitles)
                print(f"{target.name}: {total / 30:.1f} s, {total} frames ({taken} photographed), made in {time.monotonic() - begun:.0f} s", flush=True)
    except KeyboardInterrupt:
        sys.exit("Stopped")
    except (OSError, ValueError) as e:
        sys.exit(f"Could not render: {e}" + ("\nVideos not listed above were not updated." if started else ""))


if __name__ == "__main__":
    main()
