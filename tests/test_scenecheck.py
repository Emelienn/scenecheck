import copy
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from scenecheck.cli import create_demo, pattern
from scenecheck.manifest import load, ManifestError
from scenecheck.media import Frame, W, H, distances, descriptor, pixel_distance, png, sheet, probe, sample
from scenecheck.review import check, ReviewError


class TempCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()


class ManifestTests(TempCase):
    def minimal(self):
        return {"version": 1, "shots": [{"id": "s1", "takes": [{"id": "a", "path": "frame.png"}]}]}

    def write(self, o, name="project.json"):
        p = self.root / name
        p.write_text(json.dumps(o), encoding="utf-8")
        return p

    def test_defaults(self):
        p = load(self.write(self.minimal()))
        self.assertEqual(p["settings"]["sample_count"], 3)
        self.assertEqual(p["shots"][0]["selected"], "a")

    def test_bogus_version(self):
        m = self.minimal()
        m["version"] = True
        with self.assertRaises(ManifestError):
            load(self.write(m))

    def test_unknown_field(self):
        m = self.minimal()
        m["shots"][0]["paht"] = "oops"
        with self.assertRaisesRegex(ManifestError, "unknown field"):
            load(self.write(m))

    def test_duplicates(self):
        m = self.minimal()
        m["shots"].append(copy.deepcopy(m["shots"][0]))
        m["shots"][-1]["id"] = "S1"
        with self.assertRaisesRegex(ManifestError, "duplicate shot"):
            load(self.write(m))

    def test_duplicate_json_keys(self):
        path = self.root / "project.json"
        path.write_text('{"version":1,"version":1,"shots":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ManifestError, "duplicate object key"):
            load(path)

    def test_missing_selected(self):
        m = self.minimal()
        m["shots"][0]["selected"] = "not-a-take"
        with self.assertRaisesRegex(ManifestError, "does not name"):
            load(self.write(m))

    def test_path_escape(self):
        m = self.minimal()
        m["shots"][0]["takes"][0]["path"] = "../frame.png"
        with self.assertRaisesRegex(ManifestError, "escapes"):
            load(self.write(m))
        p = load(self.write(m), allow_external=True)
        self.assertEqual(p["shots"][0]["takes"][0]["display"], "frame.png")

    def test_symlink_escape(self):
        # Windows runners may lack symlink creation permissions.
        with tempfile.TemporaryDirectory() as external:
            src = Path(external) / "outside.png"
            src.write_bytes(b"fake")
            try:
                (self.root / "frame.png").symlink_to(src)
            except OSError:
                self.skipTest("symlink not available")
            with self.assertRaisesRegex(ManifestError, "escapes"):
                load(self.write(self.minimal()))

    def test_url_and_playlist_refused(self):
        for bad in ("https://example.invalid/a.png", "list.m3u8", "//server/share/a.jpg"):
            m = self.minimal()
            m["shots"][0]["takes"][0]["path"] = bad
            with self.subTest(path=bad), self.assertRaises(ManifestError):
                load(self.write(m), allow_external=True)

    def test_bad_numeric(self):
        for settings in ({"sample_count": False}, {"frozen_pixel_max": -1}, {"aspect_ratio": "0:9"},
                         {"reference_hash_min": 2}, {"duration_min": 5, "duration_max": 1}):
            m = self.minimal()
            m["settings"] = settings
            with self.subTest(settings=settings), self.assertRaises(ManifestError):
                load(self.write(m))

    def test_unrecognized_group(self):
        m = self.minimal()
        m["shots"][0]["group"] = "missing"
        with self.assertRaisesRegex(ManifestError, "unknown reference group"):
            load(self.write(m))

    def test_reference_must_be_still(self):
        m = self.minimal()
        m["reference_groups"] = {"x": {"refs": ["video.mp4"]}}
        with self.assertRaisesRegex(ManifestError, "still images"):
            load(self.write(m))


class DescriptorTests(TempCase):
    def mkframe(self, rgb):
        pixels = bytes(rgb) * (W * H)
        h, hist = descriptor(pixels)
        return Frame(0, pixels, h, hist)

    def test_identical_descriptor(self):
        a = self.mkframe((1, 23, 45))
        self.assertEqual(distances(a, a), (0, 0.0))
        self.assertEqual(pixel_distance(a, a), 0)

    def test_color_independent_of_hash(self):
        red = self.mkframe((255, 0, 0))
        blue = self.mkframe((0, 0, 255))
        self.assertEqual(distances(red, blue), (0, 1.0))
        self.assertAlmostEqual(pixel_distance(red, blue), 2 / 3, places=5)

    def test_pixel_spatially_sensitive(self):
        halves = bytes([0, 0, 0]) * (W * H // 2) + bytes([255, 255, 255]) * (W * H // 2)
        h, hist = descriptor(halves)
        a = Frame(0, halves, h, hist)
        reversed_ = halves[::-1]
        h, hist = descriptor(reversed_)
        b = Frame(0, reversed_, h, hist)
        # Whole-image color/hist descriptors can match despite spatial differences.
        self.assertEqual(distances(a, b), (0, 0.0))
        self.assertEqual(pixel_distance(a, b), 1.0)

    def test_png_and_contact_sheet_dimensions(self):
        a = self.mkframe((1, 2, 3))
        p = self.root / "a.png"
        png(p, W, H, a.pixels)
        self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", p.read_bytes()[16:24]), (W, H))
        p = self.root / "sheet.png"
        sheet(p, [a, None], cols=5)
        self.assertEqual(struct.unpack(">II", p.read_bytes()[16:24]), (W * 2 + 24, H + 16))


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths, self.tags = [], []
    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for k, v in attrs:
            if k in ("src", "href") and v and not v.startswith("#"):
                self.paths.append(v)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.report = create_demo(cls.root / "demo", verbose=False)
        cls.dest = cls.root / "demo" / "review"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "scenecheck", *map(str, args)], capture_output=True, text=True, timeout=60)

    def test_synthetic_demo_counts(self):
        s = self.report["summary"]
        self.assertEqual((s["shots"], s["takes"], s["readable_takes"], s["samples"], s["errors"]), (5, 7, 7, 11, 0))
        self.assertEqual(s["selected_with_findings"], 4)

    def test_positive_and_negative_reference(self):
        a, b = self.report["shots"][0]["takes"]
        self.assertNotIn("reference_outlier", a["finding_codes"])
        self.assertIn("reference_outlier", b["finding_codes"])
        self.assertEqual(b["reference_checks"][0]["color_distance"], 1.0)

    def test_reuse_detected(self):
        codes = self.report["summary"]["finding_counts"]
        self.assertGreaterEqual(codes["near_duplicate"], 1)
        self.assertEqual(codes["duplicate_asset"], 1)

    def test_frozen_vs_moving(self):
        static = self.report["shots"][3]["takes"][0]
        motion = self.report["shots"][4]["takes"][1]
        self.assertTrue(static["freeze_check"]["possible_hold"])
        self.assertFalse(motion["freeze_check"]["possible_hold"])
        self.assertLess(static["freeze_check"]["max_pixel_distance"], motion["freeze_check"]["max_pixel_distance"])

    def test_declared_continuity_and_aspect(self):
        codes = self.report["summary"]["finding_counts"]
        self.assertEqual(codes["continuity_expected"], 1)
        self.assertEqual(codes["continuity_change"], 1)
        self.assertEqual(codes["aspect_mismatch"], 1)
        self.assertEqual(codes["resolution_low"], 1)
        self.assertEqual(self.report["shots"][4]["take_pairs"][0]["a"], "wide")

    def test_html_relative_links_and_pngs(self):
        h = (self.dest / "index.html").read_text(encoding="utf-8")
        parser = Links()
        parser.feed(h)
        self.assertGreater(len(parser.paths), 8)
        self.assertNotIn("http://", h)
        self.assertNotIn("https://", h)
        self.assertNotIn(str(self.root), h)
        for name in parser.paths:
            self.assertTrue((self.dest / name).is_file(), name)
        sheet_path = self.dest / self.report["sheets"][0]["path"]
        m = probe(sheet_path)
        self.assertEqual((m["width"], m["height"]), (768, 272))

    def test_standalone_report_embeds_only_generated_assets(self):
        import base64
        html = (self.dest / "index-standalone.html").read_text(encoding="utf-8")
        parser = Links()
        parser.feed(html)
        self.assertGreater(len(parser.paths), 8)
        self.assertTrue(all(x.startswith(("data:image/png;base64,", "data:application/json;base64,")) for x in parser.paths))
        pngs = [x for x in parser.paths if x.startswith("data:image/png;base64,")]
        self.assertTrue(all(base64.b64decode(x.split(",", 1)[1]).startswith(b"\x89PNG") for x in pngs))
        embedded_report = next(x for x in parser.paths if x.startswith("data:application/json;base64,"))
        self.assertEqual(json.loads(base64.b64decode(embedded_report.split(",", 1)[1])), self.report)

    def test_cli_warnings_exit_and_deterministic(self):
        result = self.cli("check", self.root / "demo" / "project.json", "--out", self.root / "rerun", "--quiet", "--fail-on", "warning")
        self.assertEqual(result.returncode, 3, result.stderr)
        rerun = json.loads((self.root / "rerun" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(self.report, rerun)

    def test_cli_missing_media_report(self):
        m = {"version": 1, "title": '<script>alert("x")</script>',
             "shots": [{"id": "missing", "takes": [{"id": "a", "path": "no.png"}]}]}
        path = self.root / "missing.json"
        path.write_text(json.dumps(m), encoding="utf-8")
        r = self.cli("check", path, "--out", self.root / "missing-report", "--quiet")
        self.assertEqual(r.returncode, 3, r.stderr)
        report = json.loads((self.root / "missing-report" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["errors"], 1)
        html = (self.root / "missing-report" / "index.html").read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;alert", html)
        self.assertNotIn('<script>alert("x")</script>', html)

    def test_non_destructive_existing_output(self):
        dest = self.root / "keep"
        dest.mkdir()
        (dest / "important.txt").write_text("do not delete", encoding="utf-8")
        r = self.cli("check", self.root / "demo" / "project.json", "--out", dest, "--quiet")
        self.assertEqual(r.returncode, 2)
        self.assertEqual((dest / "important.txt").read_text(encoding="utf-8"), "do not delete")

    def test_corrupt_png_exit_never(self):
        path = self.root / "broken.png"
        path.write_bytes(b"broken")
        project = self.root / "broken.json"
        project.write_text('{"version":1,"shots":[{"id":"s","takes":[{"id":"a","path":"broken.png"}]}]}', encoding="utf-8")
        r = self.cli("check", project, "--out", self.root / "broken-report", "--quiet", "--fail-on", "never")
        self.assertEqual(r.returncode, 0)
        data = json.loads((self.root / "broken-report" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(data["summary"]["errors"], 1)

    def test_scaffold_no_overwrite(self):
        path = self.root / "template.json"
        r = self.cli("scaffold", path)
        self.assertEqual(r.returncode, 0, r.stderr)
        original = path.read_bytes()
        self.assertEqual(self.cli("scaffold", path).returncode, 2)
        self.assertEqual(path.read_bytes(), original)

    def test_still_sampling_one_frame(self):
        asset = self.root / "demo" / "media" / "reference.png"
        m = probe(asset)
        self.assertIsNone(m["duration"])
        self.assertEqual(len(sample(asset, m, 7)), 1)


if __name__ == "__main__":
    unittest.main()
