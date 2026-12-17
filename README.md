# AI explainer studio

![Animated explainer video, with a scene from the demo](docs/cover.png)

**[Live demo](https://wxl0304.github.io/demos/explainer.html)** · **[Case study](https://wxl0304.github.io/ai-skills-hub/projects/animated-explainer-video/)**

Turns one storyboard file into animated explainers in two languages and two screen shapes, with subtitles and automatic checks.

This is a small, independent demo of a private video workflow, built with Claude. The private workflow adds local voices and renders MP4 video. Its code is not included here.

## Problem

One explainer in two languages and two formats is usually four separate edits. Changing a sentence means fixing timing, subtitles and layout in each.

## Quick start

Python 3.10 or later, no packages to install.

```
git clone https://github.com/WXL0304/ai-explainer-studio.git
cd ai-explainer-studio
python studio.py examples/storyboard.json out
python -m unittest discover tests
```

Open `out/video.en.16x9.html` in a browser. A finished sample is in [`examples/output`](examples/output).

## How it works

1. The storyboard holds each scene's title, narration and visual, in every language.
2. Checks run first: missing text, titles that do not fit, subtitles too fast to read, and title numbers that are not in the chart.
3. Scene length comes from the narration, so the subtitles and the animation always agree.
4. Each language and format becomes one web page with no outside files. It respects the reduced-motion setting.

## Test results

Measured on 15 December 2026.

| Check | Result |
|---|---|
| Sample storyboard | 3 scenes became 4 animated pages and 2 subtitle files with no layout or timing problems |
| Planted storyboard errors | 4 of 4 kinds found in the tests |
| Private workflow, for comparison | A 3-shot vertical video rendered with no layout warnings, once in English and once in Chinese |

## Limits

- This demo has no sound and does not export MP4.
- Text width is estimated, so very unusual fonts could still overflow.
- It has three kinds of visual: bars, steps and orbit.

## License

[MIT](LICENSE)
