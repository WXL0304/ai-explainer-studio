"""Turn a storyboard into an animated web page, subtitles and a check report (standard library only).

  python studio.py examples/storyboard.json out/

One storyboard holds every language. Subtitles, animation timing and the checks all read the same file.
"""
import contextlib
import hashlib
import json
import math
import os
import re
import sys
from decimal import Decimal
from html import escape
from pathlib import Path

SIZES = {"16:9": (1280, 720), "9:16": (720, 1280)}
SPEED = {"en": 15, "zh": 5}        # comfortable narration, characters per second
READ_LIMIT = {"en": 20, "zh": 9}   # fastest subtitle speed allowed
MARGIN = 60
SMALLEST = 16                      # smallest label in a picture, in the units of SIZES
HOLD = .5                          # seconds a finished picture stays, at least
LONGEST = 600                      # seconds for one scene


def duration(text, lang):
    """Seconds for a narration line, with a short pause after it."""
    return round(max(1.5, len(text) / SPEED[lang]) + .4, 2)


def timeline(board, lang):
    out, t = [], 0.0
    for s in board["scenes"]:
        d = seconds(s, lang)
        out.append((round(t, 2), round(t + d, 2), s))
        t += d
    return out


def seconds(scene, lang):
    """Length of one scene: as asked, or long enough for its narration and for its picture to appear."""
    return scene.get("seconds") or max(duration(scene["say"][lang], lang), round(motion(scene["visual"]) + HOLD, 2))


def stamp(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def srt(board, lang):
    return "\n".join(f"{i}\n{stamp(a)} --> {stamp(b - .1)}\n{s['say'][lang]}\n" for i, (a, b, s) in enumerate(timeline(board, lang), 1))


def width(text, size, latin=.58):
    """Rough text width: full-width characters take one em, others a little over half."""
    return sum(1.0 if ord(c) > 0x2E80 else latin for c in text) * size


def title_size(text, w, size=64):
    return min(size, (w - 2 * MARGIN) / max(width(text, 1), 1))


def sourced(board):
    """(scenes with a usable source, scenes that state facts). A scene marked "no_fact": true states none."""
    facts = [s for s in board["scenes"] if s.get("no_fact") is not True]
    return sum(has_source(s) for s in facts), len(facts)


def has_source(scene):
    src = scene.get("source")
    if not isinstance(src, dict) or not all(isinstance(src.get(k), str) for k in ("name", "url")):
        return False
    return visible(src["name"]) and bool(re.match(r"https?://[^\s/]+\.", src["url"]))


def number(x, low, high):
    return type(x) in (int, float) and low <= x <= high  # false for nan


def visible(text):
    """False for text that would leave the screen empty, such as spaces or zero-width characters."""
    return any(c.isprintable() and not c.isspace() for c in text)


def shown(value):
    """A chart value as it is drawn: every digit, never 1.2e+06."""
    text = format(Decimal(repr(value)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def numbers(title):
    """The numbers in a title. A minus sign counts after a space or an opening mark, and after words such as 到.
    A dash in 2020-2025, 5年-10年 or Plan-3 is not one. 1,234 is 1234."""
    title = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", title).replace("\N{MINUS SIGN}", "-")
    return [re.sub(r"[^-\d.]", "", x) for x in re.findall(r"(?:(?:^|(?<=[\s(（\[:：,，、=$€£¥到至为是达]))-[$€£¥]?)?\d+(?:\.\d+)?", title)]


def motion(v):
    """Seconds until a picture is complete. The numbers are those of the animations in visual() and page()."""
    return {"bars": lambda: .25 * (len(v["data"]) - 1) + .8, "steps": lambda: .4 * (len(v["items"]) - 1) + .5, "orbit": lambda: .15 * (v["count"] - 1) + .5}[v["type"]]()


def step_size(text, box):
    return min(30, title_size(text, box + 2 * MARGIN - 24))


def step_box(n, w, h):
    """Width of one box in a row of steps, or in a column when the picture is tall."""
    return w - 2 * MARGIN if h > w else (w - 2 * MARGIN) / n - 24


def form(board):
    """What makes the storyboard impossible to draw, before its content is judged."""
    if not isinstance(board, dict):
        return ["the storyboard must be an object"]
    langs, scenes = board.get("languages"), board.get("scenes")
    for key, allowed in (("languages", SPEED), ("formats", SIZES)):
        chosen = board.get(key)
        if not isinstance(chosen, list) or not chosen or not all(isinstance(x, str) and x in allowed for x in chosen) or len(set(chosen)) < len(chosen):
            return [f"{key}: choose one or more of {', '.join(allowed)}, each once"]
    text = lambda x: isinstance(x, dict) and all(isinstance(x.get(lang), str) and visible(x[lang]) for lang in langs)  # noqa: E731
    if not text(board.get("name")):
        return ["name: text is missing"]
    if not isinstance(scenes, list) or not scenes:
        return ["the storyboard has no scenes"]
    out = []
    for n, s in enumerate(scenes, 1):
        if not isinstance(s, dict) or not all(isinstance(s.get(k), dict) for k in ("title", "say", "visual")):
            out.append(f"scene {n}: title, say and visual are needed")
            continue
        if not all(isinstance(x, str) for k in ("title", "say") for x in s[k].values()):
            out.append(f"scene {n}: title and say must be text")
        if s.get("seconds") is not None and not number(s["seconds"], .5, LONGEST):
            out.append(f"scene {n}: seconds must be a number from 0.5 to {LONGEST}")
        v = s["visual"]
        kind, data, items = v.get("type"), v.get("data"), v.get("items")
        if kind == "bars":
            if not isinstance(data, list) or not data or not all(isinstance(x, list) and len(x) == 2 and text(x[0]) and number(x[1], 0, 1e12) for x in data):
                out.append(f"scene {n}: bars need data, a list of [name in every language, number that is not negative]")
            elif not any(x for _, x in data):
                out.append(f"scene {n}: at least one bar must be larger than 0")
        elif kind == "steps":
            if not isinstance(items, list) or not items or not all(map(text, items)):
                out.append(f"scene {n}: steps need items, a list of names in every language")
        elif kind == "orbit":
            if type(v.get("count")) is not int or not 1 <= v["count"] <= 24:
                out.append(f"scene {n}: orbit needs a count from 1 to 24")
        else:
            out.append(f"scene {n}: the visual must be bars, steps or orbit")
    return out


def crowded(v, lang, fmt):
    """Would labels in this picture touch each other, or be too small to read?"""
    w, h = SIZES[fmt]
    if v["type"] == "bars":
        step = (w - 2 * MARGIN) / len(v["data"])
        top = max(value for _, value in v["data"])
        names = [(width(name[lang], 28, .5), 0) for name, _ in v["data"]]
        values = [(width(shown(value), 34, .5), h * .34 * value / top) for _, value in v["data"]]  # each stands on its bar
        for row in (names, values):
            if any(a + b > 2 * step and abs(y - z) < 34 for (a, y), (b, z) in zip(row, row[1:])) or max(row[0][0], row[-1][0]) > step + 2 * MARGIN:
                return True  # it touches the next one, or the edge
    if v["type"] == "steps":
        box = step_box(len(v["items"]), w, h)
        return box < 48 or h > w and len(v["items"]) > 5 or any(step_size(item[lang], box) < SMALLEST for item in v["items"])
    return False


def check(board):
    """Find problems before rendering. Returns a list of messages."""
    if out := form(board):
        return out
    out = [f"scene {n}: a fact needs a source with a name and a link (or mark the scene \"no_fact\": true)"
           for n, s in enumerate(board["scenes"], 1) if s.get("no_fact") is not True and not has_source(s)]
    for lang in board["languages"]:
        for n, s in enumerate(board["scenes"], 1):
            where = f"{lang} scene {n}"
            if not visible(s["say"].get(lang, "")) or not visible(s["title"].get(lang, "")):
                out.append(f"{where}: text is missing")
                continue
            length = seconds(s, lang)
            if len(s["say"][lang]) / length > READ_LIMIT[lang]:
                out.append(f"{where}: {len(s['say'][lang])} characters in {length:g} s is too fast to read")
            if s.get("seconds") and length < motion(s["visual"]) + HOLD - .001:
                out.append(f"{where}: {length:g} s is too short; the picture needs {motion(s['visual']) + HOLD:g} s to appear")
            for fmt in board["formats"]:
                if title_size(s["title"][lang], SIZES[fmt][0]) < 34:
                    out.append(f"{where}: the title is too long for {fmt}")
                if crowded(s["visual"], lang, fmt):
                    out.append(f"{where}: the labels in the picture do not fit in {fmt}. Use fewer or shorter ones")
            told = {x for v in s["title"].values() for x in numbers(v)}
            if s["visual"]["type"] == "bars" and not told <= {shown(v) for _, v in s["visual"]["data"]}:
                out.append(f"{where}: the title uses a number that is not in the chart")
    return out


def visual(v, w, h, lang):
    """SVG for one scene. CSS classes animate it; every element is readable when motion is off."""
    cx, cy, parts = w / 2, h * .52, []
    if v["type"] == "bars":
        data, top = v["data"], max(x for _, x in v["data"])
        step = (w - 2 * MARGIN) / len(data)
        for i, (name, value) in enumerate(data):
            bh, x = h * .34 * value / top, MARGIN + i * step + step * .2
            base = h * .72
            parts.append(f'<rect class="grow" style="animation-delay:{.25 * i:.2f}s;transform-origin:0 {base:.0f}px" x="{x:.0f}" y="{base - bh:.0f}" width="{step * .6:.0f}" height="{bh:.0f}" rx="6"/>'
                         f'<text x="{x + step * .3:.0f}" y="{base - bh - 16:.0f}" font-size="34">{shown(value)}</text>'
                         f'<text x="{x + step * .3:.0f}" y="{base + 40:.0f}" font-size="28">{escape(name[lang])}</text>')
    elif v["type"] == "steps":
        n, tall = len(v["items"]), h > w
        for i, item in enumerate(v["items"]):
            x = cx if tall else MARGIN + (w - 2 * MARGIN) * (i + .5) / n
            y = h * (.34 + .13 * i) if tall else cy
            bw = step_box(n, w, h)
            parts.append(f'<g class="show" style="animation-delay:{.4 * i:.1f}s"><rect class="box" x="{x - bw / 2:.0f}" y="{y - 50:.0f}" width="{bw:.0f}" height="100" rx="12"/>'
                         f'<text x="{x:.0f}" y="{y + 10:.0f}" font-size="{step_size(item[lang], bw):.0f}">{escape(item[lang])}</text></g>')
    elif v["type"] == "orbit":
        r = min(w, h) * .2
        parts.append(f'<circle class="box" cx="{cx:.0f}" cy="{cy:.0f}" r="{r:.0f}"/>')
        for i in range(v["count"]):
            a = 2 * math.pi * i / v["count"]
            parts.append(f'<circle class="show" style="animation-delay:{.15 * i:.2f}s" cx="{cx + r * math.cos(a):.0f}" cy="{cy + r * math.sin(a):.0f}" r="18"/>')
    else:
        raise ValueError(f"unknown visual {v['type']}")
    return "".join(parts)


# render.py uses the names scenes, lines, time, playing and draw from the script in this page.
def page(board, lang, fmt):
    w, h = SIZES[fmt]
    scenes = []
    for a, b, s in timeline(board, lang):
        title = s["title"][lang]
        src = s.get("source") if has_source(s) else None
        note = f'<small>{"来源：" if lang == "zh" else "Source: "}<a href="{escape(src["url"])}">{escape(src["name"])}</a></small>' if src else ""
        scenes.append(f'<svg viewBox="0 0 {w} {h}" data-end="{b}" role="img" aria-label="{escape(title)}" hidden>'
                      f'<text class="title" x="{w / 2:.0f}" y="{h * .17:.0f}" font-size="{title_size(title, w):.0f}">{escape(title)}</text>{visual(s["visual"], w, h, lang)}</svg>'
                      f'<p hidden>{escape(s["say"][lang])}{note}</p>')
    return f"""<!DOCTYPE html>
<html lang="{'zh-CN' if lang == 'zh' else 'en'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(board['name'][lang])}</title>
<style>
body {{ margin: 0; background: #10161f; color: #e8edf4; font: 1.1rem/1.5 system-ui, "Segoe UI", "Microsoft YaHei", sans-serif; }}
main {{ max-width: min(100%, calc(76vh * {w} / {h})); margin: 0 auto; }}
svg {{ display: block; width: 100%; background: #18202c; }}
svg[hidden], p[hidden] {{ display: none; }}
text {{ fill: #e8edf4; text-anchor: middle; }} .title {{ font-weight: 650; }}
rect, circle {{ fill: #338ced; }} .box {{ fill: #253041; stroke: #8dbdf5; stroke-width: 2; }}
p {{ margin: 0; padding: .8rem 1rem; min-height: 4.6em; text-align: center; }}
small {{ display: block; margin-top: .3rem; color: #a9b6c6; }} a {{ color: #8dbdf5; }}
div {{ display: flex; gap: .75rem; justify-content: center; padding: .5rem; }}
button {{ font: inherit; color: inherit; background: #253041; border: 1px solid #8dbdf5; border-radius: 6px; padding: .35rem 1.1rem; cursor: pointer; }}
@media (prefers-reduced-motion: no-preference) {{
  .playing .grow {{ animation: grow .8s both ease-out; }} .playing .show {{ animation: show .5s both ease-out; }}
  @keyframes grow {{ from {{ transform: scaleY(0); }} }} @keyframes show {{ from {{ opacity: 0; transform: translateY(14px); }} }}
}}
</style>
</head>
<body>
<main class="playing">{''.join(scenes)}
<div><button id="play" type="button">{'暂停' if lang == 'zh' else 'Pause'}</button><button id="restart" type="button">{'重新播放' if lang == 'zh' else 'Restart'}</button></div></main>
<script>
const scenes = [...document.querySelectorAll("svg")], lines = [...document.querySelectorAll("p")], button = document.getElementById("play");
const labels = {json.dumps(['播放', '暂停'] if lang == 'zh' else ['Play', 'Pause'], ensure_ascii=False)};
let time = 0, last = null, playing = true;
function draw() {{
  let now = scenes.findIndex((s) => time < Number(s.dataset.end));
  if (now < 0) {{ now = scenes.length - 1; playing = false; }}
  scenes.forEach((s, i) => s.toggleAttribute("hidden", i !== now));
  lines.forEach((p, i) => p.toggleAttribute("hidden", i !== now));
  button.textContent = labels[playing ? 1 : 0];
}}
function tick(t) {{
  if (playing && last !== null) time += Math.min((t - last) / 1000, .25);
  last = t; draw(); requestAnimationFrame(tick);
}}
button.onclick = () => {{ if (!playing && time >= Number(scenes.at(-1).dataset.end)) time = 0; playing = !playing; }};
document.getElementById("restart").onclick = () => {{ time = 0; playing = true; }};
draw(); requestAnimationFrame(tick);
</script>
</body>
</html>
"""


def mark(board, lang, fmt):
    """Written into each MP4, to tell later which subtitles and which page it was made from."""
    return " ".join(f"{name} {hashlib.sha256(text.encode()).hexdigest()}" for name, text in (("subtitles", srt(board, lang)), ("page", page(board, lang, fmt))))


def comment(video):
    """The comment field of an MP4 file, or None. An MP4 is a tree of boxes, each with its length and a name of four letters.
    Only the way to the comment is read, not the video itself."""
    with open(video, "rb") as f:
        at, end = 0, os.fstat(f.fileno()).st_size
        for wanted, skip in ((b"moov", 0), (b"udta", 0), (b"meta", 4), (b"ilst", 0), (b"\xa9cmt", 0), (b"data", 8)):  # skip: a version and flags
            while True:
                f.seek(at)
                head = f.read(16)
                size, start = int.from_bytes(head[:4], "big"), at + 8
                if size == 1:  # a long box has its length after its name
                    size, start = int.from_bytes(head[8:], "big"), at + 16
                after = at + size if size else end  # 0: until the end
                if not start <= after <= end:
                    return None
                if head[4:8] == wanted:
                    break
                at = after
            at, end = start + skip, after
        f.seek(at)
        return f.read(min(max(end - at, 0), 1000)).decode("utf-8", "replace")


def outdated(board, lang, out):
    """The versions in a folder that were made from another storyboard: {name: "subtitles" or "picture"}, whichever differs."""
    told = lambda html: re.findall(r'data-end="(.*?)"|<p hidden>(.*?)(?:<small>|</p>)', html, re.S)  # noqa: E731
    found = {}
    for fmt in SIZES:
        name, now = f"{lang}.{fmt.replace(':', 'x')}", page(board, lang, fmt)
        video, html = out / f"video.{name}.mp4", out / f"video.{name}.html"
        made, wanted = comment(video) if video.is_file() else None, mark(board, lang, fmt)
        there = html.read_bytes().decode("utf-8", "replace") if html.is_file() else now
        if video.is_file() and (made or "").split()[:2] != wanted.split()[:2] or told(there) != told(now):
            found[name] = "subtitles"
        elif video.is_file() and made != wanted or there != now:
            found[name] = "picture"
    return found


@contextlib.contextmanager
def alone(out):
    """Only one program at a time may write to a folder. The system ends the lock with the program, however that ends."""
    busy = f"another render is writing to {out}. Wait for it, or choose another folder"
    made, mine = not out.exists(), False
    if not made and not out.is_dir():
        raise OSError(f"{out} is not a folder")
    try:
        out.mkdir(parents=True, exist_ok=True)
    except FileExistsError as e:
        raise OSError(busy) from e  # it came and went again just now
    windows = os.name == "nt"  # it cannot lock a folder, so there a small file in it is locked
    path = out / ".render.lock" if windows else out
    try:
        handle = os.open(path, os.O_CREAT | os.O_RDWR if windows else os.O_RDONLY)
    except FileNotFoundError as e:
        raise OSError(busy) from e  # the other one just removed the folder it had made
    try:
        try:
            if windows:
                import msvcrt
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(handle), os.stat(path)):  # locked, but no longer the folder with this name
                raise OSError("replaced")
        except OSError as e:
            raise OSError(busy) from e
        mine = True
        yield
        made = False
    finally:
        if made and mine:  # only the one that holds the lock may remove the folder, and only before it lets go
            with contextlib.suppress(OSError):
                out.rmdir()  # only if it is still empty
        os.close(handle)


def replaceable(names, out):
    """A finished file may take the place of a file, never of a folder or a link."""
    for name in names:
        path = out / name
        if path.is_symlink() or path.exists() and not path.is_file():
            raise ValueError(f"{path} is not a file. Move it away first")


def build(board, out):
    problems = check(board)
    if problems:
        raise ValueError("fix the storyboard first:\n  " + "\n  ".join(problems))
    files = {}
    for lang in board["languages"]:
        files[f"subtitles.{lang}.srt"] = srt(board, lang).encode()
        files.update({f"video.{lang}.{fmt.replace(':', 'x')}.html": page(board, lang, fmt).encode() for fmt in board["formats"]})
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    replaceable(files, out)
    for name, data in files.items():  # only now, when every text is complete
        (out / name).write_bytes(data)
    return list(files)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        board = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        if problems := check(board):
            raise ValueError("fix the storyboard first:\n  " + "\n  ".join(problems))
        out = Path(sys.argv[2]).resolve()
        with alone(out):
            made = build(board, out)
            old = {name: why for lang in board["languages"] for name, why in outdated(board, lang, out).items()}
    except (OSError, ValueError, KeyError, RecursionError) as e:
        sys.exit(f"Could not build: {e}")
    for lang in board["languages"]:
        print(f"{lang}: {timeline(board, lang)[-1][1]:.1f} s, {len(board['scenes'])} scenes, no layout or timing problems")
    print("sources: {} of {} factual scenes".format(*sourced(board)))
    print("\n".join(made))
    if old:
        print(f"Made from an earlier storyboard: {', '.join(f'{name} (other {why})' for name, why in old.items())}. Run render.py again")


if __name__ == "__main__":
    main()
