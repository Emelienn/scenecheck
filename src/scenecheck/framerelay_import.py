"""Translate FrameRelay v1 *input* manifests into local SceneCheck manifests.

This importer never runs FrameRelay, opens its audio, reads captions, or
claims to reconstruct a rendered timeline. It imports ordered visual files
and explicit video windows only.
"""
from __future__ import annotations

import json
from math import gcd
from pathlib import Path

from .manifest import ManifestError, fail, label, local_path, num, obj, STILL_EXT, unique_keys


def import_manifest(source: Path, target: Path, *, first: int = 1, last: int | None = None) -> dict:
    root = source.resolve().parent
    if target.resolve().parent != root:
        fail("output", "write the imported SceneCheck manifest alongside the original FrameRelay manifest to preserve relative local paths")
    if target.resolve() == source.resolve():
        fail("output", "cannot overwrite the FrameRelay manifest")
    try:
        if source.stat().st_size > 2_000_000:
            fail("FrameRelay manifest", "too large (limit 2 MB)")
        raw = json.loads(source.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys,
                         parse_constant=lambda x: fail("FrameRelay manifest", f"invalid {x}"))
    except (OSError, UnicodeError, json.JSONDecodeError) as e:
        fail("FrameRelay manifest", str(e))
    o = obj(raw, "FrameRelay manifest")
    if type(o.get("version")) is not int or o["version"] != 1:
        fail("FrameRelay manifest.version", "expected input manifest version 1")
    canvas = obj(o.get("canvas", {}), "FrameRelay canvas")
    # Same canvas dimension ranges as the published FrameRelay v1 schema.
    w = num(canvas.get("width", 1080), "canvas.width", 240, 2160, integer=True)
    h = num(canvas.get("height", 1920), "canvas.height", 240, 3840, integer=True)
    if w % 2 or h % 2:
        fail("canvas", "FrameRelay canvas dimensions must be even")
    g = gcd(w, h)
    shots = o.get("shots")
    if not isinstance(shots, list) or not 1 <= len(shots) <= 500:
        fail("FrameRelay shots", "expected 1–500 entries")
    if last is None:
        last = len(shots)
    if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(shots):
        fail("shot range", f"expected inclusive range within 1–{len(shots)}")
    if last-first+1 > 100:
        fail("shot range", "SceneCheck accepts at most 100 shots; choose --first-shot and --last-shot")
    title = label(o.get("title", "FrameRelay input"), "FrameRelay title")
    out = {"version": 1, "title": title, "settings": {"aspect_ratio": f"{w//g}:{h//g}"},
           "reference_groups": {}, "shots": []}
    for i in range(first, last+1):
        where = f"FrameRelay shot {i}"
        src = obj(shots[i-1], where)
        path, display = local_path(src.get("visual"), root, where + ".visual", False)
        start = num(src.get("video_start", 0), where + ".video_start", 0, 7200)
        duration = src.get("duration")
        if duration is not None:
            duration = num(duration, where + ".duration", .001, 600)
        take = {"id": "source", "path": display}
        if path.suffix.lower() in STILL_EXT:
            if start:
                fail(where, "video_start cannot be used with a still image")
            take["note"] = "Source still only; rendered motion, animation, fades and duration are not applied here."
        else:
            if start:
                take["inspect_start"] = start
            if duration is not None:
                take["inspect_duration"] = duration
            take["note"] = (
                "Source video window only; renderer crop, fades, fps conversion and end-frame holds are not simulated."
                if duration is not None else
                "Source video from declared video_start to source end; no explicit duration is provided. Rendered length may differ."
            )
        out["shots"].append({"id": f"shot-{i:03d}", "title": f"FrameRelay shot {i}",
                             "selected": "source", "takes": [take]})
    try:
        with target.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(out, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
    except FileExistsError as e:
        raise ManifestError("output already exists; choose a different manifest path") from e
    return out
