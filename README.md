# SceneCheck

**A local shot-review deck for animation, generated video, and short-film continuity.** Compare alternate takes, review selected-shot contact sheets, catch apparent re-use, and inspect declared continuity without uploading footage.

[Русская инструкция](README.ru.md) · [Manifest schema](manifest.schema.json) · [Validation notes](VALIDATION.md)

SceneCheck is an offline review stage, **not** a video generator, face recognizer, lip-sync validator, or editor. It supports manually curated references and continuity tags, then surfaces *review leads* with visible evidence. Human editors decide whether a change, static frame or reuse is intentional.

## Why this exists

Creators assembling short films from separately generated clips often have many alternate takes, shifting color palettes or composition, and inconsistent manually tracked costumes, props or locations. Looking for the right frame in dozens of folders loses time. SceneCheck turns a structured manifest into a portable review deck: an offline HTML report with local frame thumbnails, PNG contact sheets and machine-readable JSON.

## Quick start

Requirements: Python 3.10+ and local **FFmpeg / ffprobe** on PATH. The Python package has no runtime dependencies. The synthetic demo also needs an FFmpeg build with the `libx264` encoder. Install from this repository:

```sh
python -m pip install .
scenecheck doctor
scenecheck demo --out demo
```

Open `demo/review/index.html` in a browser. The demo creates synthetic geometric shapes, one static video and one moving test pattern; deliberately includes several flags. No private assets, AI service, account or network request are used.

Don't want to install? Run with the source directly:

```sh
# macOS / Linux
PYTHONPATH=src python -m scenecheck demo --out demo
# Windows PowerShell
$env:PYTHONPATH = "src"
python -m scenecheck demo --out demo
```

After a demo, create a project:

```sh
scenecheck scaffold project.json
# Put your own assets in media/, edit project.json and choose your takes
scenecheck check project.json --out review
```

A new or empty output directory is required. Existing nonempty reports are never overwritten. Run with a different `--out` when revising a project.

## What you get

- **Review dashboard** — total shots/takes/frame samples, issues, and selected shots needing attention.
- **Contact sheets** — up to 25 selected shots per PNG, in manifest order. Gray cells represent unreadable media. Each sheet includes an order mapping in the HTML and JSON.
- **Side-by-side alternatives** — per-take sample strip, media dimensions/duration/fps/codec, notes, reference distances and pairwise middle-sample distances. Nothing is selected automatically.
- **Reference comparison** — sample frames compared to still image references from the declared scene group. Each sample explains closest-reference threshold decisions.
- **Visual difference strips** — actual left/right thumbnails with an unaligned warm-color pixel-change heatmap, changed-pixel ratio and mean RGB distance; compare reference vs take and selected vs alternative.
- **Revision comparison** — compare two historical JSON reports by stable shot IDs, selected source file/range, settings and finding identities, without reopening footage.
- **FrameRelay v1 input import** — convert ordered visual sources and explicit source-video ranges into a SceneCheck project; review before rendering.
- **Reuse checks** — compare selected takes across distinct shots only. Exact bytes via SHA-256 **and equal inspected source range**; visually similar representative frames via two perceptual descriptors. Different ranges of one video are not automatically identical shots.
- **Possible hold detection** — compare sampled video frames using hash, histogram and spatial RGB difference. A held shot may be intentional.
- **Declared continuity checklist** — compare manual wardrobe/location/prop fields against group expectations and previous comparable shots; mark intentional boundaries with `break_before`.
- **Technical checks** — reads media with local FFmpeg; flags missing/corrupt files, aspect mismatch, low resolution, duration outside configurable bounds and limited sampling.
- **Portable report** — `index.html`, `report.json`, `assets/*.png`. Copy the complete report folder to another offline machine, or use `--standalone` to additionally generate one HTML file with embedded thumbnails and a downloadable JSON report (64 MB raw-assets limit). The demo includes that portable version.

The HTML deck has search by shot/file/note, flagged-shot and selected-take filters, adjustable browser zoom and print styles. No CDN or remote JavaScript.

## Manifest example

```json
{
  "version": 1,
  "title": "Short film — episode 01",
  "settings": {
    "sample_count": 3,
    "aspect_ratio": "9:16",
    "min_short_edge": 480,
    "duration_min": 2,
    "duration_max": 15
  },
  "reference_groups": {
    "kitchen": {
      "title": "Kitchen scene",
      "refs": ["media/kitchen-reference.png"],
      "expected": {"wardrobe": "yellow sweater", "location": "kitchen"}
    }
  },
  "shots": [
    {
      "id": "s01",
      "title": "Opening dialogue",
      "group": "kitchen",
      "continuity": {"wardrobe": "yellow sweater", "location": "kitchen"},
      "selected": "a",
      "takes": [
        {"id": "a", "path": "media/s01-a.mp4", "note": "Original"},
        {"id": "b", "path": "media/s01-b.mp4", "note": "Alternative framing"}
      ]
    }
  ]
}
```

Manifest paths are local and relative to the manifest's directory by default. It accepts common still and video types: PNG, JPEG, WebP, BMP, PPM, TIFF, MP4, MOV, MKV, AVI, WebM, M4V. Successful support depends on your FFmpeg build and codecs. Remote URLs, network shares and playlist extensions are refused. Trusted external local files can be enabled explicitly with `--allow-external`. Reports omit absolute external paths, but filenames, notes, thumbnails and tag text may still be sensitive.

- Shot IDs and take IDs are case-insensitively unique in their respective scopes.
- `group` is optional and refers to a key in `reference_groups`.
- If `selected` is omitted, the first declared take is used.
- `break_before: true` suppresses the previous-shot declared continuity change check at that boundary, but **does not** suppress group expectations, visual duplicate detection or technical findings.
- Continuity fields are human labels. Matching is case-insensitive; no text is read from the video.
- The manifest limit is 100 shots, 12 takes per shot, 12 references per group and 240 total media entries. Limits keep local scan resource use and report readability reasonable.

A starter manifest is provided in [examples/project.json](examples/project.json); substitute your own paths.

## Thresholds

All values below are configurable in the manifest's optional `settings`.

| Setting | Default | Method |
|---|---:|---|
| sample_count | 3 | Number of interior seek targets per video, 1–7. Images use one sample. |
| duplicate_hash_max | 5 | Cross-shot dHash Hamming distance ≤ this. |
| duplicate_color_max | 0.12 | Cross-shot RGB histogram distance ≤ this; both must pass. |
| reference_hash_min | 22 | A sample matches a reference if hash distance is *below* this and color distance is below its threshold. |
| reference_color_min | 0.33 | A majority of samples missing all such reference matches produces a review flag. |
| frozen_hash_max | 2 | For videos ≥0.9s and ≥3 decoded samples, every pair must be ≤ this. |
| frozen_color_max | 0.04 | Same requirement for histogram distance. |
| frozen_pixel_max | 0.012 | Same requirement for mean normalized absolute RGB pixel difference. |
| aspect_ratio | 9:16 | Use W:H or `any` to skip aspect review. |
| aspect_tolerance | 0.10 | Relative deviation from expected display ratio. |
| min_short_edge | 0 | Minimum pixel dimension, 0 disables. |
| duration_min | 0 | Seconds, video only; 0 disables. |
| duration_max | 0 | Seconds, video only; 0 disables. |
| comparison_limit | 120 | Maximum generated difference strips (0–480, 0 disables). |
| comparison_pixel_delta | 24 | Per-channel changed coordinate threshold (1–255). |

**Interpretation:** dHash compares adjacent luminance cells, 0–64 bits different. RGB histogram uses 64 coarse bins; distance 0–1 (total variation). Spatial RGB distance 0–1 is used for hold checks to avoid treating moving patterns with unchanged global colors as static. Frames are sampled into 144×256 letterboxed RGB thumbnails with aspect preserved by FFmpeg. These are cheap visual heuristics, not semantic similarity or identity detection.

If a shot is a deliberate hold, palette change, new camera angle, intentional cut or repeat, review the evidence and use your editorial judgment.

### Inspect a source-video range

For a particular video take add optional `inspect_start` (seconds from source start, default 0) and `inspect_duration` (positive seconds; omission means source end). Both fields apply to videos only.

```json
{"id": "cut-a", "path": "media/long-take.mp4", "inspect_start": 3.2, "inspect_duration": 2.4}
```

Sampling targets stay within the available source interval. A requested end beyond the file produces an explicit `inspection_clipped` warning and checks the available portion only; a start at or beyond the file, or a requested range with unavailable duration, is an error. Source duration metadata is retained, and duration thresholds/possible-hold checks refer to the **inspected** portion. Timing is still approximate on VFR or decoder seeks. This is inspection, not editing or trimming output media.

### Read the visual difference strip

On a take, expand **Reference vs take** or **Selected vs alternate**. The first two panels are representative source thumbnails; the third highlights coordinates where the maximum absolute difference in any RGB channel reaches `comparison_pixel_delta` (default 24/255). The changed-pixel fraction includes the entire letterboxed thumbnail. Mean absolute RGB distance is separately normalized to 0–1. Images are not spatially registered, so normal camera movements, crops and lighting variation can create strong differences.

Reference pairs use the middle decoded sample and closest reference by summed normalized hash/color distances. Selected-vs-alternate strips use each take’s middle decoded sample. All alternate pair descriptors are also listed, but only selected-vs-alternate and closest-reference pairs receive an image strip. `comparison_limit` caps images in manifest order; generated/skipped counts appear in the report. Setting it to 0 disables strips while retaining numeric checks. Changing the pixel delta threshold affects heatmap/changed fraction only, not continuity warnings.

## Compare project revisions

Keep stable shot IDs when iterating, then run:

```sh
scenecheck check project-before.json --out review-before
scenecheck check project-after.json --out review-after
scenecheck diff review-before/report.json review-after/report.json --out delta
```

Open `delta/index.html`; `delta/delta.json` contains structured results.

- Compare selected source SHA-256 and inspected source range, selected take, shot order and continuity/group tags.
- Capture newly listed, no-longer-listed, persisting and evidence-changed findings. Pairwise reuse identity stays stable if shot order reverses.
- Highlight version and settings changes. A warning disappearing is not evidence that continuity was fixed; changed settings or sampling can explain it.
- Schema v1 reports from SceneCheck 0.1.0 are accepted. Legacy reports without explicit inspection metadata are treated as full-source review.
- Use `--fail-on new-error` or `--fail-on new-warning` for exit 3 when new findings meet that condition. Default is `never`. No source assets are reopened/copied, but report text may still reveal private filenames, labels and notes.

## Import FrameRelay source manifests

[FrameRelay](https://github.com/Emelienn/framerelay) is an independent open-source finishing pipeline. SceneCheck can inspect its *source visuals* using the public **input manifest v1** format (not FrameRelay plan/output JSON).

```sh
scenecheck import-framerelay episode.json --out episode.scenecheck.json
scenecheck check episode.scenecheck.json --out continuity-review
```

The generated JSON must be placed alongside the source manifest so relative local paths stay valid. Existing files are never overwritten. For larger projects use `--first-shot 101 --last-shot 200` (inclusive, up to 100 shots/part, IDs retain original shot numbers). Canvas ratio, ordered visual paths, explicit video start and duration are mapped. Audio paths, captions, prompts and other production-specific fields are not imported. There is no FrameRelay runtime dependency.

Import does **not** simulate renderer crop, transitions, zoom/pan, voice-derived length, fps conversion, codec output or padded end-frame holds. Absent explicit video duration, the source is inspected to its available end; stills are inspected as original images only. The tool does not claim to validate the rest of the FrameRelay manifest. Add reference groups and manual continuity tags to the converted project if needed.

## JSON and exit codes

The report schema has `schema_version: 1`, tool version, effective settings, ordered shot/take objects, sample thumbnail paths, inspection windows, reference/pair distances, comparison images/metrics, group data, summary and findings (`severity`, `code`, optional shot/take ID and evidence). No telemetry or absolute local asset path by default.

```sh
scenecheck check project.json --out review-ci --fail-on warning --standalone
```

- **0:** report generated and selected exit policy passed. `demo` always returns 0 if generation succeeds, even though its own examples contain warnings.
- **2:** input, process, dependency or output-path failure. Read stderr.
- **3:** report was generated, but contains findings matching the exit policy (`error` default, `warning` includes errors). Use `--fail-on never` if you always want a successful pipeline exit when the report exists.

The report itself is always retained when exit 3 is returned.

## What it cannot prove

- Sampled frame checks may miss events between sample targets and can misclassify similar composition, subtle movement, palette shifts or intentionally static imagery.
- Displayed timestamps are seek targets, not verified per-frame presentation timestamps. Variable frame rate, short clips or unavailable metadata may reduce sample coverage.
- Whole-frame thumbnail comparison is sensitive to different crop, camera angles, padding, lighting and compression. Do not equate distances with identity, character design correctness or story consistency.
- A repeated file can be a valid reuse. Missing/corrupt file results are technical errors; visual and declared-tag findings are review warnings.
- No speech, audio timing, lip sync, OCR, object detection, facial recognition or scene understanding is performed.

## Development

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
scenecheck demo --out demo
node tests/test_report_ui.cjs demo/review/index.html # optional Node.js logic test
```

CI is configured for Linux and Windows with Python 3.10/3.12 and FFmpeg. Test fixtures generate synthetic local geometry and FFmpeg test patterns, not copyrighted or user media.

Contributions are welcome: report a reproducible manifest using synthetic or shareable assets, include OS/Python/FFmpeg versions, and avoid sending private footage. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

MIT license. This is a new independent project, not a distribution of any creator's proprietary production assets, voice models or animation engines.
