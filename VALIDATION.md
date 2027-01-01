# Validation — SceneCheck 0.2.0

This release was exercised locally on Linux (Python 3.12.16, FFmpeg/ffprobe 7.1.6) with only newly generated, synthetic visual media.

## Verified

- **41 Python tests passed** (29 original regression checks + 12 new tests). Includes real CLI/FFmpeg integration, source-range bounds, exact-source reuse distinctions, comparison PNG metrics/cap, revision results/legacy compatibility, input/path validation, corruption handling, no overwrite of existing results, deterministic JSON, escaped HTML, portable data-URI report, freeze/dynamic distinction, and contact sheet geometry.
- **4 JavaScript logic scenarios** passed against the actual generated report's script using a dependency-free DOM model: search, flagged-shot toggle, selected-take toggle, and resetting/counting.
- Built `scenecheck_local-0.2.0-py3-none-any.whl`, installed in a clean temporary directory using `pip --no-index --no-deps`, and ran the installed package's doctor, demo, check and revision comparison successfully.
- The synthetic demo inspected **5 shots / 7 readable takes / 11 sampled frame images**, with 12 intentional review flags, zero media errors and 7 new visual-difference PNGs.
- Actual 464×272 triptychs were decoded and visually checked. Identical sample comparison: 0% changed pixels and zero mean RGB distance. Opposite-palette synthetic comparison: 100% changed pixels, normalized mean RGB distance 0.261002 at pixel threshold 24.
- The previous exact-byte reuse / visually close frame / manually declared wardrobe / landscape/low-resolution checks continue to work. Intentionally held video flagged; moving test video not flagged by default hold thresholds.
- Actual revision test: selected source replaced (1), selected range changed (1), removed/added (1 each), unchanged selected source (2); deliberately introduced one missing input (new error), and eight older findings were no longer listed. Four persisted. Settings changed is clearly disclosed. This is a synthetic mixed-result revision, not a workflow accuracy claim.
- The existing FrameRelay 0.2.0 synthetic demo generator was run separately, producing its genuine v1 **input manifest**. SceneCheck imported that manifest and reviewed all 3 visual sources with 0 errors/flags. Voice paths and caption content were not transferred.
- Actual source-window import and FFmpeg scan passed with Cyrillic, spaces and ampersands in local paths, even with console output forced to ASCII. UTF-8 JSON/HTML contents remained intact, and no shell interpolation was used.
- Python 3.10 grammar check (`ast.parse(..., feature_version=(3,10))`) passed for every source/test file. A supplemental 3.12 token check prevents nested/reused-quote f-strings not reliably rejected by feature_version. The known nested f-string import failure in 0.1.0's 3.10 CI was refactored.
- The local installed package generated a 483,640-byte self-contained demo HTML; relative report assets and embedded PNG/JSON payloads were verified.

## Not verified locally

- Actual rendered-browser interaction and mobile appearance: the local Chromium executable was unavailable; filter behavior was tested against a DOM model instead. No claim of visual browser E2E testing.
- Actual Python 3.10 interpreter, Windows/macOS execution and GitHub Actions for **0.2.0**: CI is configured for Windows and Linux Python 3.10/3.12; run CI on the published release to verify. Python 3.10 grammar/token checks are not a substitute for OS/interpreter execution.
- Third-party users, external adoption, production-footage performance or accuracy across real-world character styles. This is a new tool; no adoption claims are made.

Reproduce:

```sh
python -m pip install .
scenecheck doctor
python -m unittest discover -s tests -v
scenecheck demo --out demo
node tests/test_report_ui.cjs demo/review/index.html
scenecheck diff demo/review/report.json demo/review/report.json --out delta --fail-on new-error
```
