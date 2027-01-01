# Validation

This release was exercised locally on Linux (Python 3.12.16, FFmpeg/ffprobe 7.1.6) with only newly generated, synthetic visual media.

## Verified

- **29 Python tests** passed, including real CLI and FFmpeg integration, input/path validation, corruption and missing-file handling, no overwrite of existing results, deterministic JSON, escaped HTML, portable data-URI report, reference/alternate checks, freeze/dynamic distinction, and contact sheet geometry.
- **4 JavaScript logic scenarios** passed against the actual generated report's script using a dependency-free DOM model: search, flagged-shot toggle, selected-take toggle, and resetting/counting.
- Built `scenecheck_local-0.1.0-py3-none-any.whl`, installed into a clean temporary directory using `pip --no-index --no-deps`, and ran the installed package's demo successfully.
- The synthetic demo inspected **5 shots / 7 readable takes / 11 sampled frame images**, with 12 review flags and zero media errors.
- The reference-matching selected take was not flagged; the alternate palette (RGB histogram distance = 1.0) was flagged.
- Exact byte reuse, visually close representative frames, manually declared wardrobe mismatch/change, landscape aspect and low short edge were all identified.
- An intentionally held clip had max spatial RGB distance ≈0.000009 and was flagged; the moving test pattern had max ≈0.03792 and was not flagged by the default hold thresholds.
- Decoded and visually checked the synthetic 768×272 PNG contact sheet; relative report assets and embedded PNG/JSON payloads were verified.
- Generated reproducible local HTML and JSON reports, including the 270 KB standalone HTML preview.

## Not verified

- Actual rendered-browser interaction and mobile appearance: the local Chromium executable was unavailable; filter behavior was tested against a DOM model instead. No claim of visual browser E2E testing.
- Windows/macOS execution and GitHub Actions runs: CI is configured for Windows and Linux but has not been run on GitHub here.
- Third-party users, external adoption, production-footage performance or accuracy across real-world character styles. This is a new tool; no adoption claims are made.

Reproduce:

```sh
python -m pip install .
scenecheck doctor
python -m unittest discover -s tests -v
scenecheck demo --out demo
node tests/test_report_ui.cjs demo/review/index.html
```
