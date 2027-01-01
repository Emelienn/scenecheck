"""Small command-line entrypoint and completely synthetic demo generator."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

from . import __version__
from .manifest import load, ManifestError
from .media import png, run, MediaError
from .review import check, ReviewError
from .revision import compare_files, RevisionError
from .framerelay_import import import_manifest


def healthy() -> bool:
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if path:
            try:
                line = run([tool, "-version"], timeout=8).decode(errors="replace").splitlines()[0]
                print(f"OK   {line}")
            except (MediaError, IndexError):
                print(f"FAIL {tool} cannot run")
                ok = False
        else:
            print(f"FAIL {tool} not found on PATH")
            ok = False
    return ok


def write_json(path: Path, data: dict):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


EXAMPLE = {
    "version": 1,
    "title": "New visual continuity project",
    "settings": {"sample_count": 3, "aspect_ratio": "9:16", "min_short_edge": 480},
    "reference_groups": {
        "scene-a": {
            "title": "Scene A reference",
            "refs": ["media/reference.png"],
            "expected": {"wardrobe": "yellow sweater", "location": "kitchen"},
        },
    },
    "shots": [{
        "id": "s01", "title": "Opening", "group": "scene-a",
        "continuity": {"wardrobe": "yellow sweater", "location": "kitchen"},
        "selected": "take-a",
        "takes": [
            {"id": "take-a", "path": "media/shot01-a.mp4", "note": "First candidate"},
            {"id": "take-b", "path": "media/shot01-b.mp4"},
        ],
    }],
}


def pattern(path: Path, *, alt: bool = False, shift: int = 0, w: int = 288, h: int = 512) -> None:
    """Abstract geometric shapes (no real characters, recordings or third-party assets)."""
    colors = [(31, 57, 78), (229, 180, 90), (221, 88, 98), (127, 207, 183)] if not alt else [(111, 32, 140), (131, 27, 149), (156, 50, 164), (159, 53, 174)]
    a, b, c, d = colors
    rows = bytearray()
    for y in range(h):
        for x in range(w):
            xx = (x - shift) / w
            yy = y / h
            px = a
            if (xx - .51) ** 2 + ((yy - .33) * .75) ** 2 < .065:
                px = b
            if .28 < xx < .75 and .49 < yy < .83:
                px = c
            if .12 < xx < .23 and .16 < yy < .9:
                px = d
            rows.extend(px)
    png(path, w, h, bytes(rows))


def create_demo(dest: Path, *, verbose: bool = True) -> dict:
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ReviewError("demo destination must be new or empty")
    dest.mkdir(parents=True, exist_ok=True)
    media = dest / "media"
    media.mkdir()
    pattern(media / "reference.png")
    pattern(media / "variation.png", shift=3)
    pattern(media / "outlier.png", alt=True)
    pattern(media / "landscape.png", w=480, h=270)
    # A two-second intentionally frozen clip from our own geometric image.
    run(["ffmpeg", "-nostdin", "-v", "error", "-loop", "1", "-i", str(media / "reference.png"),
         "-t", "2", "-r", "12", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-threads", "1", str(media / "static.mp4")])
    # Dynamic abstract clip to demonstrate actual sampling rather than all-image-only testing.
    motion = media / "motion.mp4"
    run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=12",
         "-t", "2", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-threads", "1", str(motion)])
    m = {
        "version": 1, "title": "SceneCheck synthetic demo",
        "settings": {"sample_count": 3, "min_short_edge": 288, "aspect_ratio": "9:16"},
        "reference_groups": {"room": {"title": "Warm geometric palette", "refs": ["media/reference.png"],
                                       "expected": {"wardrobe": "gold", "location": "room"}}},
        "shots": [
            {"id": "s01", "title": "Reference-matching opener", "group": "room",
             "continuity": {"wardrobe": "gold", "location": "room"},
             "selected": "good", "takes": [{"id": "good", "path": "media/reference.png"}, {"id": "alt", "path": "media/outlier.png", "note": "Deliberate palette drift"}]},
            {"id": "s02", "title": "Suspiciously close reuse", "group": "room",
             "continuity": {"wardrobe": "gold", "location": "room"},
             "takes": [{"id": "near", "path": "media/variation.png"}]},
            {"id": "s03", "title": "Intentional exact reuse — verify", "group": "room",
             "continuity": {"wardrobe": "silver", "location": "room"},
             "takes": [{"id": "reuse", "path": "media/reference.png"}]},
            {"id": "s04", "title": "Review static motion", "group": "room", "break_before": True,
             "continuity": {"wardrobe": "gold", "location": "room"},
             "takes": [{"id": "static", "path": "media/static.mp4"}]},
            {"id": "s05", "title": "Different scene and aspect", "break_before": True,
             "takes": [{"id": "wide", "path": "media/landscape.png"}, {"id": "motion", "path": "media/motion.mp4"}]},
        ],
    }
    write_json(dest / "project.json", m)
    return check(load(dest / "project.json"), dest / "review", verbose=verbose, standalone=True)


def show_summary(r: dict, out: Path) -> None:
    s = r["summary"]
    print(f"Reviewed {s['shots']} shots, {s['readable_takes']}/{s['takes']} readable takes, {s['samples']} sample frames.")
    print(f"{s['warnings']} review flags; {s['errors']} media errors. Selected shots with findings: {s['selected_with_findings']}.")
    print(f"HTML: {out / 'index.html'}")
    print(f"JSON: {out / 'report.json'}")
    if (out / "index-standalone.html").is_file():
        print(f"Standalone HTML: {out / 'index-standalone.html'}")


def get_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scenecheck", description="Offline scene/take continuity review. No AI or uploads required.")
    p.add_argument("--version", action="version", version=__version__)
    sp = p.add_subparsers(dest="command", required=True)
    scan = sp.add_parser("check", help="Inspect a manifest and create an offline report")
    scan.add_argument("manifest", type=Path)
    scan.add_argument("--out", type=Path, required=True, help="New or empty destination directory")
    scan.add_argument("--allow-external", action="store_true", help="Allow trusted local assets outside the manifest directory")
    scan.add_argument("--quiet", action="store_true", help="Print summary only")
    scan.add_argument("--standalone", action="store_true", help="Also embed all generated thumbnails and JSON into one portable HTML file")
    scan.add_argument("--fail-on", choices=("error", "warning", "never"), default="error",
                      help="Exit 3 if selected severity is present (report is still saved)")
    demo = sp.add_parser("demo", help="Create synthetic local media, a sample manifest, and a real report")
    demo.add_argument("--out", type=Path, required=True, help="New or empty demo directory")
    demo.add_argument("--quiet", action="store_true")
    scaffold = sp.add_parser("scaffold", help="Write an editable starter project JSON (does not generate media)")
    scaffold.add_argument("path", type=Path)
    diff = sp.add_parser("diff", help="Compare two prior report.json files without reopening media")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--out", type=Path, required=True, help="New or empty destination directory")
    diff.add_argument("--fail-on", choices=("new-error", "new-warning", "never"), default="never",
                      help="Exit 3 for the selected category of newly listed findings")
    imp = sp.add_parser("import-framerelay", help="Convert a FrameRelay v1 input manifest to source-review project JSON")
    imp.add_argument("manifest", type=Path)
    imp.add_argument("--out", type=Path, required=True, help="New JSON file alongside the input manifest")
    imp.add_argument("--first-shot", type=int, default=1, help="First shot number (1-based, inclusive)")
    imp.add_argument("--last-shot", type=int, help="Last shot number (1-based, inclusive)")
    sp.add_parser("doctor", help="Check availability of FFmpeg and ffprobe")
    return p


def main(argv: list[str] | None = None) -> int:
    # Preserve native console encoding (e.g. historic Windows code pages),
    # escaping only characters the console cannot represent.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = get_parser().parse_args(argv)
    try:
        if args.command == "doctor":
            return 0 if healthy() else 2
        if args.command == "scaffold":
            args.path.parent.mkdir(parents=True, exist_ok=True)
            with args.path.open("x", encoding="utf-8") as f:
                json.dump(EXAMPLE, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f"Starter manifest: {args.path}. Replace the example paths with your media.")
            return 0
        if args.command == "demo":
            r = create_demo(args.out, verbose=not args.quiet)
            show_summary(r, args.out / "review")
            return 0  # Synthetic demo deliberately exercises warnings.
        if args.command == "diff":
            d = compare_files(args.before, args.after, args.out)
            s = d["summary"]
            print(f"{s['new_findings']} new findings; {s['no_longer_present']} no longer listed; {s['evidence_changed']} evidence changes.")
            print(f"HTML: {args.out / 'index.html'}")
            print(f"JSON: {args.out / 'delta.json'}")
            if (args.fail_on == "new-error" and s["new_errors"]) or (args.fail_on == "new-warning" and s["new_findings"]):
                return 3
            return 0
        if args.command == "import-framerelay":
            converted = import_manifest(args.manifest, args.out, first=args.first_shot, last=args.last_shot)
            print(f"Imported {len(converted['shots'])} source shots into {args.out}")
            print("Source visuals/windows only. Add references and continuity tags before review if needed.")
            return 0
        project = load(args.manifest, allow_external=args.allow_external)
        r = check(project, args.out, verbose=not args.quiet, standalone=args.standalone)
        show_summary(r, args.out)
        s = r["summary"]
        if args.fail_on != "never" and (s["errors"] or (args.fail_on == "warning" and s["warnings"])):
            return 3
        return 0
    except (ManifestError, ReviewError, RevisionError, MediaError, OSError) as exc:
        print(f"scenecheck: {exc}", file=sys.stderr)
        return 2
