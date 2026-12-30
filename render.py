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
p { position: fixed; left: 5%; right: 5%; bottom: 3%; min-height: 0; padding: 0; font-size: 30px; line-height: 1.35; }
p small { font-size: 18px; } p a { text-decoration: none; }"""
SOURCE_ONLY = "p { font-size: 0 !important; }"

# Runs in the page after studio.py's own script, and uses its `time`, `playing`, `scenes`, `lines` and `draw`.
SETUP = """async (style) => {
  playing = false;
  document.head.append(Object.assign(document.createElement("style"), { textContent: style }));
  await document.fonts.ready;
  const hold = (seconds) => document.getAnimations().map((a) => {
    a.pause(); a.currentTime = seconds * 1000;
    return a.effect.getComputedTiming().endTime / 1000;
  });
  const painted = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  const show = (t, start) => { time = t; draw(); return hold(t - start); };
  // Without the wait, a busy computer photographs the frame before this one.
  window.seek = async (t, start) => { show(t, start); await painted(); };
  // Shows a scene in its final state and shrinks a long subtitle until it is clear of the picture.
  // Returns how long the scene moves, or null when the subtitle does not fit.
  window.prepare = (start) => {
    const moves = Math.max(0, ...show(start, start));
    hold(moves);
    const picture = scenes.find((s) => !s.hasAttribute("hidden")), line = lines.find((p) => !p.hidden);
    const lowest = Math.max(...[...picture.querySelectorAll("text, rect, circle")].map((e) => e.getBoundingClientRect().bottom));
    for (let size = 30; size >= 22; size -= 1) {
      line.style.fontSize = size + "px";
      if (line.getBoundingClientRect().top >= lowest + 4) return moves;
    }
    return null;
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


def render(page, html, lines, size, target, fps=30, scale=1.5, subtitles=True):
    """Write one MP4. Returns (frames in the video, frames photographed)."""
    w, h = size
    page.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)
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
        if moving[start] is None:
            raise ValueError(f"{target.stem} scene {n}: the subtitle is too long to fit under the picture. Shorten it, or use --no-subtitles")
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
    try:
        board = json.loads(Path(a.storyboard).read_text(encoding="utf-8"))
        versions = {f"{lang}.{fmt.replace(':', 'x')}": (lang, fmt) for lang in board["languages"] for fmt in board["formats"]}
        if unknown := set(a.only or []) - set(versions):
            raise ValueError(f"{', '.join(sorted(unknown))} is not in this storyboard. Choose from {', '.join(versions)}")
        find(BROWSERS, "CHROME"), find(["ffmpeg"], "FFMPEG")  # before any file is written
        studio.build(board, a.out)
        with chrome() as page:
            for name in dict.fromkeys(a.only or versions):
                lang, fmt = versions[name]
                target, begun = Path(a.out) / f"video.{name}.mp4", time.monotonic()
                total, taken = render(page, Path(a.out) / f"video.{name}.html", studio.timeline(board, lang), studio.SIZES[fmt], target,
                                      subtitles=not a.no_subtitles)
                print(f"{target.name}: {total / 30:.1f} s, {total} frames ({taken} photographed), made in {time.monotonic() - begun:.0f} s", flush=True)
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"Could not render: {e}")


if __name__ == "__main__":
    main()
