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

<!-- self-check:start -->
## Project evaluation

**On track. Performance 83, delivery 89, pass line 75** (each out of 100, evaluated 2026-12-22, next 2027-01-22).

Goal: Turn one storyboard into correct videos in every planned language and format, without paid tools.

Taken from the project's brief and its built-in quality check. The brief sets no weights, so every measure counts the same.

| Measure | Weight | Target | Measured | Points | Result | Evidence |
|---|---:|---|---|---:|---|---|
| Videos completed from one storyboard | 17 | 4 | 4 | 16.7 | Met | Test render, 16 December 2026 |
| Layout warnings | 17 | 0 | 0 | 16.7 | Met | Automatic report of the same render |
| Languages rendered | 17 | 2 (English and Chinese) | 2 | 16.7 | Met | Test film, 1 December 2026 |
| Screen formats rendered | 17 | 3 (wide, vertical and square) | 3 | 16.7 | Met | Test film, 1 December 2026 |
| Paid services called | 17 | 0 | 0 | 16.7 | Met | All tools run on the local computer |
| Statements checked against a source | 17 | 100% | - | 0.0 | Not evaluated | No count was kept during the tests |

Gates, which no score can replace:

- Met: No layout or timing warning is left. 0 warnings in the render of 16 December 2026.
- Met: Planted errors are caught. 4 of 4 kinds found in the tests.

| Gap | Cause | Corrective action | Done when | Status |
|---|---|---|---|---|
| Accuracy of the statements was not measured | The storyboard has no field for a source | Add a source to every factual line and count them in the check | The report shows 100% of factual lines with a source | Open |

Delivery, 89 of 100:

| Area | Score | Reason |
|---|---:|---|
| Documentation | 15/15 | The README gives the commands, explains how one storyboard becomes four pages, links to a finished sample, and states that the public version has no sound or MP4 export. |
| Reproducibility | 20/20 | It needs only Python 3.10. The storyboard and its finished output are both included, and a test confirms that they still match. |
| Testing | 20/20 | 5 of 5 automated tests passed on 22 December 2026. They build every version and confirm that four kinds of planted error are found. GitHub runs them after every change to the main version. |
| Business value | 9/20 | It renders finished videos in English and Chinese, and the public demo works. No published topic is recorded for it, so it earns 9 of the 12 points for use and result. Benefit and feedback have not been recorded. |
| Security | 15/15 | The privacy check of 22 December 2026 found nothing. The finished pages load no outside files, and text is made safe before it is shown. The license and the automatic tests' read-only access are stated. |
| Maintainability | 10/10 | Version 1.0.0 is released with a changelog. The contributing notes say which tests to run, and generated files stay out of the repository except for the chosen sample. |

Where points were lost, and how to win them back:

| Area | Points | Why | Improvement | Done when |
|---|---:|---|---|---|
| Business value | -4 | The time saved was not measured | Change one sentence in all four versions, once with this workflow and once in a normal video editor. Time both. | Both times are on this page |
| Business value | -4 | No feedback from viewers has been collected | Show the video to at least 5 people. Ask each to repeat the main point and name one unclear scene. | The answers and the changes made are recorded |
| Business value | -3 | No published topic is recorded for this workflow | Choose one topic, give every fact a source, and publish the finished video in both languages. | A public link to the video and its source list |

[How projects are evaluated](https://wxl0304.github.io/projects/#self-check)
<!-- self-check:end -->

## Limits

- This demo has no sound and does not export MP4.
- Text width is estimated, so very unusual fonts could still overflow.
- It has three kinds of visual: bars, steps and orbit.

## License

[MIT](LICENSE)
