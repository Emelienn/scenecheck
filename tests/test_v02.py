"""Regression and integration checks for the 0.2 visual/revision/import workflow."""
from __future__ import annotations

import ast
import copy
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import tokenize
import unittest

from scenecheck.cli import create_demo
from scenecheck.manifest import load, ManifestError
from scenecheck.media import Frame, W, H, descriptor, inspection_window, MediaError, visual_compare, png
from scenecheck.revision import compare_files


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class CompatibilityTests(unittest.TestCase):
    def test_python_310_grammar_and_fstrings(self):
        # Python 3.12 feature_version alone still accepts some PEP 701 f-string
        # constructs; supplement grammar check with lexical checks in 3.12+.
        root = Path(__file__).resolve().parents[1]
        paths = sorted((root / "src").rglob("*.py")) + sorted((root / "tests").rglob("*.py"))
        self.assertGreater(len(paths), 8)
        fstart = getattr(tokenize, "FSTRING_START", None)
        fend = getattr(tokenize, "FSTRING_END", None)
        for path in paths:
            with self.subTest(path=path.name):
                source = path.read_text(encoding="utf-8")
                ast.parse(source, filename=str(path), feature_version=(3, 10))
                if fstart is None:
                    # On CPython 3.10/3.11 the actual compile grammar rejects
                    # unsupported syntax. No 3.12 f-string token types exist.
                    compile(source, str(path), "exec")
                    continue
                delimiters = []
                for token in tokenize.generate_tokens(io.StringIO(source).readline):
                    if token.type == fstart:
                        self.assertFalse(delimiters, f"nested f-string at {path}:{token.start}")
                        raw = token.string
                        delimiter = raw[-3:] if raw.endswith(("'''", '"""')) else raw[-1]
                        delimiters.append(delimiter)
                    elif token.type == fend:
                        delimiters.pop()
                    elif delimiters and token.type == tokenize.STRING:
                        self.assertNotIn(delimiters[-1], token.string, f"reused f-string quote at {path}:{token.start}")
                        self.assertNotIn(chr(92), token.string, f"backslash in f-string expression at {path}:{token.start}")
                    elif delimiters and token.type == tokenize.COMMENT:
                        self.fail(f"comment in f-string expression at {path}:{token.start}")


class VisualUnitTests(unittest.TestCase):
    def frame(self, rgb):
        pixels = bytes(rgb) * (W * H)
        h, hist = descriptor(pixels)
        return Frame(0.0, pixels, h, hist)

    def test_identical_and_different_visual_metrics(self):
        a, b = self.frame((100, 100, 100)), self.frame((124, 101, 100))
        same, strip = visual_compare(a, a, threshold=24)
        self.assertEqual(same["changed_fraction"], 0)
        self.assertEqual(same["pixel_distance"], 0)
        self.assertEqual(len(strip), (W*3+32)*(H+16)*3)
        different, strip = visual_compare(a, b, threshold=24)
        self.assertEqual(different["changed_fraction"], 1.0)
        self.assertAlmostEqual(different["pixel_distance"], 25/(255*3), places=5)
        higher, _ = visual_compare(a, b, threshold=25)
        self.assertEqual(higher["changed_fraction"], 0)

    def test_true_source_window_bounds(self):
        meta = {"kind": "video", "duration": 3.0}
        w = inspection_window(meta, 1.25, 2.0)
        self.assertEqual((w["start"], w["end"], w["duration"]), (1.25, 3.0, 1.75))
        self.assertTrue(w["clipped"])
        with self.assertRaises(MediaError):
            inspection_window(meta, 3.0, 1)
        with self.assertRaises(MediaError):
            inspection_window({"kind": "video", "duration": None}, 1.0, None)
        with self.assertRaises(MediaError):
            inspection_window({"kind": "image", "duration": None}, 1.0, None)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
class UpgradeFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.demo = cls.root / "demo"
        cls.before = create_demo(cls.demo, verbose=False)
        cls.before_path = cls.demo / "review" / "report.json"
        m = read(cls.demo / "project.json")
        # A real revision: choose the alternate, fix declared wardrobe, trim an
        # existing video, remove one shot, add a missing file, change a setting.
        m["title"] = "Second revision"
        m["settings"]["comparison_limit"] = 1
        m["shots"][0]["selected"] = "alt"
        m["shots"][2]["continuity"]["wardrobe"] = "gold"
        m["shots"][3]["takes"][0]["inspect_start"] = .5
        m["shots"][3]["takes"][0]["inspect_duration"] = .8
        m["shots"].pop(4)
        m["shots"].append({"id": "s06", "takes": [{"id": "missing", "path": "media/absent.png"}]})
        cls.manifest = write(cls.demo / "revised.json", m)
        result = cls.cli("check", cls.manifest, "--out", cls.demo / "revised-review", "--quiet")
        if result.returncode != 3:
            raise AssertionError(result.stdout + result.stderr)
        cls.after_path = cls.demo / "revised-review" / "report.json"
        cls.after = read(cls.after_path)
        cls.delta_path = cls.demo / "delta"
        cls.delta_cli = cls.cli("diff", cls.before_path, cls.after_path, "--out", cls.delta_path, "--fail-on", "new-error")
        cls.delta = read(cls.delta_path / "delta.json")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def cli(cls, *args, env=None):
        return subprocess.run([sys.executable, "-m", "scenecheck", *map(str, args)], capture_output=True,
                              encoding="utf-8", errors="replace", timeout=60, env=env)

    def test_real_diff_assets_and_threshold_explanations(self):
        self.assertEqual(self.before["comparisons"]["generated"], 7)
        near = self.before["shots"][0]["takes"][0]["reference_comparison"]
        alt = self.before["shots"][0]["takes"][1]
        self.assertEqual(near["changed_fraction"], 0)
        self.assertEqual(alt["selected_comparison"]["changed_fraction"], 1.0)
        self.assertTrue(alt["reference_checks"][0]["closest_hash_pass"])
        self.assertFalse(alt["reference_checks"][0]["closest_color_pass"])
        p = self.demo / "review" / alt["selected_comparison"]["image"]
        self.assertEqual(struct.unpack(">II", p.read_bytes()[16:24]), (464, 272))
        h = (self.demo / "review" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Reference vs take", h)
        self.assertIn("Selected vs alternate", h)
        self.assertIn("Changed pixels", h)
        self.assertNotIn(str(self.root), h)

    def test_comparison_limit_is_explicit(self):
        self.assertEqual(self.after["comparisons"]["generated"], 1)
        self.assertGreater(self.after["comparisons"]["skipped"], 0)

    def test_differing_windows_arent_byte_reuse(self):
        m = {"version":1,"settings":{"comparison_limit":0,"duplicate_hash_max":0,"duplicate_color_max":0.0},
             "shots":[{"id":"a","takes":[{"id":"t","path":"media/motion.mp4","inspect_start":.1,"inspect_duration":.4}]},
                      {"id":"b","takes":[{"id":"t","path":"media/motion.mp4","inspect_start":1.1,"inspect_duration":2}]},
                      {"id":"c","takes":[{"id":"t","path":"media/motion.mp4","inspect_start":3}]}]}
        source = write(self.demo / "windows.json", m)
        dest = self.demo / "windows-review"
        r = self.cli("check", source, "--out", dest, "--quiet")
        self.assertEqual(r.returncode, 3, r.stderr)
        data = read(dest / "report.json")
        a, b, c = [s["takes"][0] for s in data["shots"]]
        self.assertTrue(b["inspection"]["clipped"])
        self.assertTrue(c["error"])
        self.assertTrue(all(.099999 <= x["time"] <= .500001 for x in a["samples"]))
        self.assertTrue(all(1.099999 <= x["time"] <= 2.000001 for x in b["samples"]))
        self.assertEqual(data["summary"]["unique_decoded_paths"], 1)
        self.assertEqual(data["summary"]["unique_sample_windows"], 3)
        self.assertFalse(any(f["code"] == "duplicate_asset" for f in data["findings"]))
        self.assertTrue(any(f["code"] == "inspection_clipped" for f in data["findings"]))

    def test_real_revision_delta(self):
        self.assertEqual(self.delta_cli.returncode, 3, self.delta_cli.stderr)
        d = self.delta
        rows = {s["id"]: s for s in d["shots"]}
        self.assertEqual(rows["s01"]["status"], "changed_source")
        self.assertTrue(rows["s01"]["selection_changed"])
        self.assertEqual(rows["s03"]["status"], "same_source")
        self.assertTrue(rows["s03"]["continuity_changed"])
        self.assertEqual(rows["s04"]["status"], "changed_range")
        self.assertEqual(rows["s05"]["status"], "removed")
        self.assertEqual(rows["s06"]["status"], "added")
        self.assertGreaterEqual(d["summary"]["new_errors"], 1)
        self.assertGreater(d["summary"]["no_longer_present"], 0)
        self.assertEqual([x["name"] for x in d["settings_changed"]], ["comparison_limit"])
        html = (self.delta_path / "index.html").read_text(encoding="utf-8")
        self.assertIn("Settings", html)
        self.assertIn("No longer listed", html)
        self.assertNotIn(str(self.root), html)

    def test_reorder_same_duplicate_pair(self):
        old = copy.deepcopy(self.before)
        new = copy.deepcopy(self.before)
        f = next(f for f in new["findings"] if f["code"] == "duplicate_asset")
        other = f["evidence"]
        f["shot"], other["other_shot"] = other["other_shot"], f["shot"]
        f["take"], other["other_take"] = other["other_take"], f["take"]
        # The reordered relation remains the same finding identity.
        new["shots"].reverse()
        oldp = write(self.demo / "old-order.json", old)
        newp = write(self.demo / "new-order.json", new)
        result = compare_files(oldp, newp, self.demo / "reorder-delta")
        self.assertEqual(result["summary"]["new_findings"], 0)
        self.assertEqual(result["summary"]["no_longer_present"], 0)
        self.assertEqual(result["summary"]["evidence_changed"], 1)
        self.assertGreater(result["summary"]["order_changed"], 0)

    def test_legacy_report_inferred_window(self):
        legacy = copy.deepcopy(self.before)
        legacy["scenecheck_version"] = "0.1.0"
        legacy["settings"].pop("comparison_limit")
        legacy["settings"].pop("comparison_pixel_delta")
        for shot in legacy["shots"]:
            for take in shot["takes"]:
                take.pop("inspection")
        legacy_path = write(self.demo / "legacy.json", legacy)
        result = compare_files(legacy_path, self.before_path, self.demo / "legacy-delta")
        self.assertTrue(result["versions_differ"])
        self.assertEqual(result["summary"]["shots"]["same_source"], 5)
        self.assertEqual(result["summary"]["new_findings"], 0)

    def test_diff_bad_input_and_no_overwrite(self):
        malformed = self.demo / "malformed.json"
        malformed.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        r = self.cli("diff", malformed, self.after_path, "--out", self.demo / "bad-diff")
        self.assertEqual(r.returncode, 2)
        r = self.cli("diff", self.before_path, self.after_path, "--out", self.delta_path)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(read(self.delta_path / "delta.json"), self.delta)

    def test_import_actual_schema_source_only_unicode_path(self):
        # Real local files with spaces and non-ASCII; & must be treated as a literal
        # path character, not shell syntax. No voice file is present on purpose.
        root = self.demo / "Моя сцена"
        root.mkdir()
        image = root / "Мама & сцена.png"
        clip = root / "Дубль с пробелом.mp4"
        shutil.copyfile(self.demo / "media" / "reference.png", image)
        shutil.copyfile(self.demo / "media" / "motion.mp4", clip)
        fr = {"$schema":"../manifest.schema.json","version":1,"title":"Русский сериал",
              "canvas":{"width":1080,"height":1920,"fps":24},"shots":[
                  {"visual":image.name,"voice":"missing.wav","caption":"DO NOT COPY THIS","duration":2,"motion":"push"},
                  {"visual":clip.name,"duration":.8,"video_start":.4,"transition":"fade"}
              ]}
        source = write(root / "frame project.json", fr)
        imported = root / "scenecheck project.json"
        env = os.environ | {"PYTHONIOENCODING":"ascii"}
        r = self.cli("import-framerelay", source, "--out", imported, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = read(imported)
        self.assertNotIn("DO NOT COPY THIS", imported.read_text(encoding="utf-8"))
        self.assertNotIn("missing.wav", imported.read_text(encoding="utf-8"))
        self.assertEqual(data["settings"]["aspect_ratio"], "9:16")
        self.assertEqual(data["shots"][1]["takes"][0]["inspect_start"], .4)
        self.assertEqual(data["shots"][1]["takes"][0]["inspect_duration"], .8)
        self.assertNotIn("inspect_duration", data["shots"][0]["takes"][0])
        review = root / "результат"
        r = self.cli("check", imported, "--out", review, "--quiet", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = read(review / "report.json")
        self.assertEqual((data["summary"]["readable_takes"], data["summary"]["errors"]), (2, 0))
        v = data["shots"][1]["takes"][0]
        self.assertTrue(all(.399999 <= s["time"] <= 1.200001 for s in v["samples"]))
        self.assertIn("Мама & сцена.png", json.dumps(data, ensure_ascii=False))

    def test_import_shot_slice_and_path_boundary(self):
        source = self.demo / "fr-range.json"
        data = {"version":1,"shots":[{"visual":"media/reference.png"} for _ in range(105)]}
        write(source, data)
        out = self.demo / "fr-converted.json"
        r = self.cli("import-framerelay", source, "--out", out)
        self.assertEqual(r.returncode, 2)
        r = self.cli("import-framerelay", source, "--out", out, "--first-shot", 101, "--last-shot", 105)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([s["id"] for s in read(out)["shots"]], [f"shot-{i:03d}" for i in range(101,106)])
        original = out.read_bytes()
        self.assertEqual(self.cli("import-framerelay", source, "--out", out, "--last-shot", 5).returncode, 2)
        self.assertEqual(out.read_bytes(), original)
        forbidden = self.demo / "fr-escape.json"
        write(forbidden, {"version":1,"shots":[{"visual":"../escape.png"}]})
        self.assertEqual(self.cli("import-framerelay", forbidden, "--out", self.demo / "escape-result.json").returncode, 2)
        self.assertEqual(self.cli("import-framerelay", source, "--out", self.root / "different.json", "--last-shot", 5).returncode, 2)


if __name__ == "__main__":
    unittest.main()
