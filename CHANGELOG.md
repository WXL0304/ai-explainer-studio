# Changelog

## Unreleased

- `render.py` makes 1080p MP4 videos with burned-in subtitles from the same storyboard. It needs Chrome, Chromium or Edge, and FFmpeg
- The files in the output folder change together, only when every one is finished, also with `studio.py`; a second render for the same folder is refused
- The check now refuses scene lengths and chart values that cannot be right, empty lists, unknown visuals, labels that touch or are too small, and scenes too short for their picture to appear
- Chart values show every digit: 1234567, not 1.23457e+06
- A scene without a set length lasts until its picture is complete, even when the narration is very short
- The web pages and subtitles of the sample are unchanged

## 1.1.0 (2026-12-22)

- Every scene that states a fact now needs a source with a name and a link. The build stops without one, and the page shows the source under the subtitle
- A scene that states no fact can be marked `"no_fact": true`
- The build reports how many factual scenes have a source
- Existing storyboards need these fields before they build again

## 1.0.0 (2026-12-15)

- First public version
