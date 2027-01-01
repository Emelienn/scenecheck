# Changelog

## 0.2.0

- Actual reference/take and selected/alternate pixel-difference PNG strips, changed-pixel ratios and explicit threshold explanations.
- Video source inspection windows with clipped-range warnings; exact duplicate findings distinguish separate source ranges.
- Revision comparison CLI, HTML and JSON; source/range/selection/order/tag differences and finding identity comparison, including v0.1 reports.
- FrameRelay input manifest v1 source conversion, range selection, local path boundaries, no audio/caption import.
- Python 3.10 f-string compatibility fix and grammar/token regression tests; safer output on limited console encodings.

## 0.1.0

- Strict versioned manifest, local path checks, per-scene reference groups, alternate takes and manual continuity fields.
- FFmpeg/ffprobe sampling and metadata review, SHA-256 reuse, dHash and RGB-histogram visual comparisons.
- Possible static-hold review using spatial RGB distance as an additional motion-sensitive measure.
- Searchable, printable offline report, JSON export, ordered PNG contact sheets and optional standalone HTML.
- Synthetic demo, starter manifest, package entry point, test suite and Linux/Windows CI configuration.
