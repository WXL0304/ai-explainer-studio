# Changelog

## Unreleased

- `render.py` makes 1080p MP4 videos with burned-in subtitles from the same storyboard. It needs Chrome, Chromium or Edge, and FFmpeg
- The web pages and subtitles are unchanged

## 1.1.0 (2026-12-22)

- Every scene that states a fact now needs a source with a name and a link. The build stops without one, and the page shows the source under the subtitle
- A scene that states no fact can be marked `"no_fact": true`
- The build reports how many factual scenes have a source
- Existing storyboards need these fields before they build again

## 1.0.0 (2026-12-15)

- First public version
