"""Manifest validation, including path boundaries and predictable defaults."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
LIMIT = 240  # Protect both UI readability and local processing time.
MEDIA_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".ppm", ".tif", ".tiff",
             ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
STILL_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".ppm", ".tif", ".tiff"}
DEFAULTS = {
    "sample_count": 3,
    "duplicate_hash_max": 5,
    "duplicate_color_max": .12,
    "reference_hash_min": 22,
    "reference_color_min": .33,
    "frozen_hash_max": 2,
    "frozen_color_max": .04,
    "frozen_pixel_max": .012,
    "aspect_ratio": "9:16",
    "aspect_tolerance": .10,
    "min_short_edge": 0,
    "duration_min": 0.0,
    "duration_max": 0.0,
    "comparison_limit": 120,
    "comparison_pixel_delta": 24,
}


class ManifestError(ValueError):
    """Readable input validation error."""


def fail(where: str, message: str) -> None:
    raise ManifestError(f"{where}: {message}")


def obj(v: Any, where: str) -> dict:
    if not isinstance(v, dict):
        fail(where, "must be an object")
    return v


def fields(o: dict, allowed: set[str], where: str) -> None:
    unexpected = o.keys() - allowed
    if unexpected:
        fail(where, f"unknown field(s): {', '.join(sorted(unexpected))}")


def label(v: Any, where: str, *, maximum: int = 300) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > maximum or any(ord(c) < 32 for c in v):
        fail(where, f"must be non-empty text of at most {maximum} characters without controls")
    return v.strip()


def identifier(v: Any, where: str) -> str:
    if not isinstance(v, str) or not ID.fullmatch(v) or v.endswith("."):
        fail(where, "must be a 1–64 character ASCII identifier (letters, digits, dot, underscore, hyphen)")
    return v


def num(v: Any, where: str, lo: float, hi: float, *, integer: bool = False) -> int | float:
    # bool is an int subclass; never accept it for a numeric setting.
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or not math.isfinite(v):
        fail(where, f"must be a number in [{lo}, {hi}]")
    if integer and not isinstance(v, int):
        fail(where, "must be an integer")
    return v


def ratio(v: str) -> float | None:
    if v == "any":
        return None
    if not isinstance(v, str) or not re.fullmatch(r"[1-9][0-9]{0,3}:[1-9][0-9]{0,3}", v):
        fail("settings.aspect_ratio", "use W:H (e.g. 9:16) or 'any'")
    a, b = map(int, v.split(":"))
    return a / b


def settings(v: Any) -> dict:
    o = obj(v, "settings")
    fields(o, set(DEFAULTS), "settings")
    s = DEFAULTS | o
    for k in ("sample_count",):
        num(s[k], f"settings.{k}", 1, 7, integer=True)
    for k in ("duplicate_hash_max", "reference_hash_min", "frozen_hash_max"):
        num(s[k], f"settings.{k}", 0, 64, integer=True)
    for k in ("duplicate_color_max", "reference_color_min", "frozen_color_max", "frozen_pixel_max", "aspect_tolerance"):
        num(s[k], f"settings.{k}", 0, 1)
    num(s["min_short_edge"], "settings.min_short_edge", 0, 16384, integer=True)
    for k in ("duration_min", "duration_max"):
        num(s[k], f"settings.{k}", 0, 86400)
    if s["duration_max"] and s["duration_max"] < s["duration_min"]:
        fail("settings", "duration_max must not be less than duration_min")
    if s["reference_hash_min"] <= s["duplicate_hash_max"]:
        fail("settings", "reference_hash_min must exceed duplicate_hash_max")
    if s["reference_color_min"] <= s["duplicate_color_max"]:
        fail("settings", "reference_color_min must exceed duplicate_color_max")
    num(s["comparison_limit"], "settings.comparison_limit", 0, 480, integer=True)
    num(s["comparison_pixel_delta"], "settings.comparison_pixel_delta", 1, 255, integer=True)
    ratio(s["aspect_ratio"])
    return s


def local_path(raw: Any, root: Path, where: str, allow_external: bool) -> tuple[Path, str]:
    p = label(raw, where, maximum=1000)
    # No URLs/playlists/remote paths. UNC strings may reference external machines.
    if "://" in p or p.startswith(("//", "\\\\")) or "\x00" in p:
        fail(where, "must refer to a local media file, not a URL or network share")
    try:
        path = (root / p).resolve()
    except (OSError, RuntimeError) as e:
        fail(where, f"invalid local path: {e}")
    if not allow_external and not path.is_relative_to(root):
        fail(where, "path escapes the manifest directory; use --allow-external only for trusted local files")
    if path.suffix.lower() not in MEDIA_EXT:
        fail(where, f"unsupported media extension {path.suffix!r}")
    # Public reports only include root-relative paths, and no absolute external path.
    display = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
    return path, display


def tags(v: Any, where: str) -> dict[str, str]:
    o = obj(v, where)
    if len(o) > 24:
        fail(where, "at most 24 continuity fields")
    return {identifier(k, f"{where} key"): label(x, f"{where}.{k}") for k, x in o.items()}


def unique_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            fail("manifest", f"duplicate object key {key!r}")
        out[key] = value
    return out


def load(path: Path, *, allow_external: bool = False) -> dict:
    root = path.resolve().parent
    try:
        # Refuse unreasonable manifests without reading media data.
        if path.stat().st_size > 2_000_000:
            fail("manifest", "too large (limit 2 MB)")
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys, parse_constant=lambda v: fail("manifest", f"invalid {v}"))
    except (OSError, UnicodeError, json.JSONDecodeError) as e:
        fail("manifest", str(e))
    o = obj(data, "manifest")
    fields(o, {"version", "title", "settings", "reference_groups", "shots"}, "manifest")
    if type(o.get("version")) is not int or o["version"] != 1:
        fail("manifest.version", "expected integer 1")
    project = {
        "title": label(o.get("title", "Untitled continuity review"), "title"),
        "settings": settings(o.get("settings", {})),
        "reference_groups": {},
        "shots": [],
    }
    groups = obj(o.get("reference_groups", {}), "reference_groups")
    count = 0
    for gid, group in groups.items():
        identifier(gid, "reference group id")
        where = f"reference_groups.{gid}"
        group = obj(group, where)
        fields(group, {"title", "refs", "expected"}, where)
        refs = group.get("refs", [])
        if not isinstance(refs, list) or len(refs) > 12:
            fail(where + ".refs", "must be a list of up to 12 relative image paths")
        paths = []
        for i, raw in enumerate(refs):
            p, display = local_path(raw, root, f"{where}.refs[{i}]", allow_external)
            if p.suffix.lower() not in STILL_EXT:
                fail(where + ".refs", "reference files must be still images")
            if p in [x["path"] for x in paths]:
                fail(where + ".refs", "duplicate reference file")
            paths.append({"path": p, "display": display})
        count += len(paths)
        project["reference_groups"][gid] = {
            "title": label(group.get("title", gid), where + ".title"),
            "refs": paths,
            "expected": tags(group.get("expected", {}), where + ".expected"),
        }
    shots = o.get("shots")
    if not isinstance(shots, list) or not shots or len(shots) > 100:
        fail("shots", "expected 1–100 ordered shots")
    shot_ids = set()
    for i, shot in enumerate(shots):
        where = f"shots[{i}]"
        shot = obj(shot, where)
        fields(shot, {"id", "title", "group", "break_before", "continuity", "selected", "takes"}, where)
        sid = identifier(shot.get("id"), where + ".id")
        if sid.casefold() in shot_ids:
            fail(where + ".id", "duplicate shot id (case-insensitive)")
        shot_ids.add(sid.casefold())
        group = shot.get("group")
        if group is not None and (not isinstance(group, str) or group not in groups):
            fail(where + ".group", "unknown reference group")
        b = shot.get("break_before", False)
        if not isinstance(b, bool):
            fail(where + ".break_before", "must be boolean")
        takes = shot.get("takes")
        if not isinstance(takes, list) or not takes or len(takes) > 12:
            fail(where + ".takes", "expected 1–12 takes")
        take_ids, arr = set(), []
        for n, take in enumerate(takes):
            wat = f"{where}.takes[{n}]"
            take = obj(take, wat)
            fields(take, {"id", "path", "note", "inspect_start", "inspect_duration"}, wat)
            tid = identifier(take.get("id"), wat + ".id")
            if tid.casefold() in take_ids:
                fail(wat + ".id", "duplicate take id (case-insensitive)")
            take_ids.add(tid.casefold())
            p, display = local_path(take.get("path"), root, wat + ".path", allow_external)
            note = take.get("note", "")
            if note:
                note = label(note, wat + ".note", maximum=600)
            elif not isinstance(note, str):
                fail(wat + ".note", "must be text")
            start = num(take.get("inspect_start", 0), wat + ".inspect_start", 0, 86400)
            length = take.get("inspect_duration")
            if length is not None:
                length = num(length, wat + ".inspect_duration", .001, 86400)
            if p.suffix.lower() in STILL_EXT and (start or length is not None):
                fail(wat, "inspection windows apply only to videos")
            arr.append({"id": tid, "path": p, "display": display, "note": note,
                        "inspect_start": float(start), "inspect_duration": float(length) if length is not None else None})
        count += len(arr)
        selected = shot.get("selected", arr[0]["id"])
        if selected not in [x["id"] for x in arr]:
            fail(where + ".selected", "does not name a take in this shot")
        project["shots"].append({
            "id": sid, "title": label(shot.get("title", sid), where + ".title"),
            "group": group, "break_before": b, "continuity": tags(shot.get("continuity", {}), where + ".continuity"),
            "selected": selected, "takes": arr,
        })
    if count > LIMIT:
        fail("manifest", f"at most {LIMIT} media entries including references")
    return project
