"""Review orchestration. Findings are suggestions, never identity judgments."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import tempfile

from . import __version__
from .manifest import ratio
from .media import Frame, MediaError, distances, png, probe, sample, sheet, pixel_distance
from .media import W, H
from .report import render_html, standalone_html


class ReviewError(RuntimeError):
    pass


def check(project: dict, out: Path, *, verbose: bool = True, standalone: bool = False) -> dict:
    out = out.resolve()
    # Do not silently overwrite an earlier result or delete unrelated data.
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ReviewError("output must be a new directory or an empty directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".scenecheck-", dir=out.parent) as temp:
        staging = Path(temp) / "report"
        staging.mkdir()
        (staging / "assets").mkdir()
        report = review(project, staging, verbose=verbose)
        (staging / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        html = render_html(report)
        (staging / "index.html").write_text(html, encoding="utf-8")
        if standalone:
            try:
                embedded = standalone_html(html, staging)
            except ValueError as exc:
                raise ReviewError(str(exc)) from exc
            (staging / "index-standalone.html").write_text(embedded, encoding="utf-8")
        if out.exists():
            out.rmdir()
        staging.rename(out)
    return report


def review(project: dict, out: Path, *, verbose: bool) -> dict:
    settings = project["settings"]
    report = {
        "schema_version": 1, "scenecheck_version": __version__, "title": project["title"],
        "settings": settings, "reference_groups": [], "shots": [], "findings": [], "sheets": [],
        "limitations": [
            "Visual descriptors use low-resolution whole-frame dHash and RGB histograms, not facial recognition, OCR, object detection, or character identity.",
            "Only sampled frames are examined; displayed timestamps are seek targets, not verified per-frame presentation timestamps. Similar-looking shots may differ in unsampled frames; camera moves, crops, lighting, padding and compression affect distances.",
            "Continuity fields are human declarations, not automatically detected from images.",
            "Reference and freeze findings are prompts for human review, never proof of errors; an intentional cut, hold or reuse can be valid.",
        ],
    }
    cache: dict[Path, tuple[dict | None, list[Frame], str | None]] = {}
    references: dict[str, list[tuple[str, Frame]]] = {}
    representatives: list[tuple[dict, dict, Frame | None]] = []

    def finding(code, message, *, severity="warning", shot=None, take=None, ref_group=None, evidence=None):
        f = {"code": code, "severity": severity, "message": message}
        if shot:
            f["shot"] = shot["id"]
        if take:
            f["take"] = take["id"]
            take["finding_codes"].append(code)
        if ref_group:
            f["reference_group"] = ref_group
        if evidence is not None:
            f["evidence"] = evidence
        report["findings"].append(f)

    def decode(path):
        if path not in cache:
            try:
                meta = probe(path)
                frames = sample(path, meta, settings["sample_count"])
                cache[path] = meta, frames, None
            except (MediaError, OSError, ValueError) as e:
                # OS errors can reveal absolute file paths. Keep report paths local and explicit.
                cache[path] = None, [], str(e) if isinstance(e, MediaError) else "could not read media or metadata"
        return cache[path]

    def thumbnails(prefix, frames):
        arr = []
        for n, frame in enumerate(frames):
            rel = f"assets/{prefix}-{n+1}.png"
            png(out / rel, W, H, frame.pixels)
            arr.append({"time": frame.time, "thumbnail": rel, "dhash": f"{frame.hash:016x}"})
        return arr

    for gi, (gid, group) in enumerate(project["reference_groups"].items(), 1):
        ref = {"id": gid, "title": group["title"], "expected": group["expected"], "refs": []}
        references[gid] = []
        for ri, source in enumerate(group["refs"], 1):
            meta, frames, error = decode(source["path"])
            item = {"path": source["display"], "metadata": meta, "error": error, "samples": thumbnails(f"ref-{gi:03}-{ri:03}", frames)}
            ref["refs"].append(item)
            if error:
                finding("reference_unreadable", f"Reference {source['display']} is unreadable: {error}",
                        severity="error", ref_group=gid)
            else:
                references[gid].append((source["display"], frames[0]))
        report["reference_groups"].append(ref)

    ar = ratio(settings["aspect_ratio"])
    previous = None
    for si, source in enumerate(project["shots"], 1):
        if verbose:
            print(f"[{si}/{len(project['shots'])}] {source['id']}", flush=True)
        shot = {k: source[k] for k in ("id", "title", "group", "break_before", "continuity", "selected")}
        shot["takes"] = []
        group_id = source["group"]
        expected = project["reference_groups"].get(group_id, {}).get("expected", {})
        for key, value in expected.items():
            current = shot["continuity"].get(key)
            if current is None:
                finding("continuity_missing", f"Declared continuity field {key!r} is missing; check expected {value!r}.",
                        shot=shot, evidence={"field": key, "expected": value})
            elif current.casefold() != value.casefold():
                finding("continuity_expected", f"Declared {key!r} differs from group expectation.",
                        shot=shot, evidence={"field": key, "expected": value, "current": current})
        if previous and not shot["break_before"] and previous["group"] == group_id:
            for k, v in shot["continuity"].items():
                before = previous["continuity"].get(k)
                if before is not None and before.casefold() != v.casefold():
                    finding("continuity_change", f"Declared {k!r} changes from {previous['id']} without a continuity break.",
                            shot=shot, evidence={"field": k, "previous_shot": previous["id"], "before": before, "after": v})
        previous = shot
        for ti, src in enumerate(source["takes"], 1):
            meta, frames, error = decode(src["path"])
            take = {
                "id": src["id"], "path": src["display"], "note": src["note"], "selected": src["id"] == shot["selected"],
                "metadata": meta, "samples": thumbnails(f"shot-{si:03}-{ti:03}", frames), "finding_codes": [], "error": error,
                "reference_checks": [], "freeze_check": None,
            }
            shot["takes"].append(take)
            middle = frames[len(frames) // 2] if frames else None
            if take["selected"]:
                representatives.append((shot, take, middle))
            if error:
                finding("media_unreadable", f"Could not inspect take: {error}", severity="error", shot=shot, take=take)
                continue
            if ar and abs(meta["aspect_ratio"] / ar - 1) > settings["aspect_tolerance"]:
                finding("aspect_mismatch", f"Display aspect ratio differs from {settings['aspect_ratio']}.",
                        shot=shot, take=take, evidence={"display_aspect": meta["aspect_ratio"], "expected": settings["aspect_ratio"]})
            minimum = settings["min_short_edge"]
            if minimum and min(meta["width"], meta["height"]) < minimum:
                finding("resolution_low", f"Short edge is below {minimum}px.",
                        shot=shot, take=take, evidence={"width": meta["width"], "height": meta["height"]})
            if meta["kind"] == "video":
                d = meta["duration"]
                if d is None:
                    finding("duration_unknown", "Video duration is unavailable; only an initial frame may have been sampled.", shot=shot, take=take)
                elif (settings["duration_min"] and d < settings["duration_min"]) or (settings["duration_max"] and d > settings["duration_max"]):
                    finding("duration_outside", "Duration is outside the configured range.", shot=shot, take=take,
                            evidence={"duration": d, "min": settings["duration_min"], "max": settings["duration_max"]})
                if settings["sample_count"] > 1 and len(frames) < 2:
                    finding("sample_coverage", "Only one distinct/decodable sample; motion/freeze checks are inconclusive.", shot=shot, take=take)
                if d and d >= .9 and len(frames) >= 3:
                    ds = [distances(a, b) for i, a in enumerate(frames) for b in frames[i + 1:]]
                    mh = max(a for a, _ in ds)
                    mc = max(b for _, b in ds)
                    mp = max(pixel_distance(a, b) for i, a in enumerate(frames) for b in frames[i + 1:])
                    held = mh <= settings["frozen_hash_max"] and mc <= settings["frozen_color_max"] and mp <= settings["frozen_pixel_max"]
                    take["freeze_check"] = {"max_hash_distance": mh, "max_color_distance": mc, "max_pixel_distance": mp, "sample_count": len(frames), "possible_hold": held}
                    if held:
                        finding("possible_hold", "Sampled frames look nearly unchanged; verify whether the shot is intentionally static.",
                                shot=shot, take=take, evidence=take["freeze_check"])
            refs = references.get(group_id, [])
            if refs:
                mismatches = 0
                for frame in frames:
                    all_dist = [(name, *distances(frame, ref)) for name, ref in refs]
                    best = min(all_dist, key=lambda x: (x[1] / 64 + x[2], x[0]))
                    is_match = any(h < settings["reference_hash_min"] and c < settings["reference_color_min"] for _, h, c in all_dist)
                    mismatches += not is_match
                    take["reference_checks"].append({
                        "time": frame.time, "closest_reference": best[0], "hash_distance": best[1],
                        "color_distance": best[2], "within_both_thresholds": bool(is_match),
                    })
                if mismatches > len(frames) / 2:
                    finding("reference_outlier", "Most sampled frames differ from every reference on at least one visual descriptor. Review character, framing, lighting and palette manually.",
                            shot=shot, take=take, evidence={"outlier_samples": mismatches, "total_samples": len(frames)})
        # Compare alternate representatives within the same shot without selecting a winner.
        shot["take_pairs"] = []
        for i, a in enumerate(source["takes"]):
            _, af, _ = decode(a["path"])
            if not af:
                continue
            for b in source["takes"][i + 1:]:
                _, bf, _ = decode(b["path"])
                if bf:
                    h, c = distances(af[len(af)//2], bf[len(bf)//2])
                    shot["take_pairs"].append({"a": a["id"], "b": b["id"], "hash_distance": h, "color_distance": c})
        report["shots"].append(shot)

    # Reuse across distinct selected shots only. Alternatives frequently resemble each other by design.
    for i, (a, at, af) in enumerate(representatives):
        if af is None:
            continue
        for b, bt, bf in representatives[i + 1:]:
            if bf is None:
                continue
            if at["metadata"]["sha256"] == bt["metadata"]["sha256"]:
                finding("duplicate_asset", f"Selected asset is byte-identical to {a['id']}/{at['id']}; verify deliberate reuse.",
                        shot=b, take=bt, evidence={"other_shot": a["id"], "other_take": at["id"]})
            else:
                h, c = distances(af, bf)
                if h <= settings["duplicate_hash_max"] and c <= settings["duplicate_color_max"]:
                    finding("near_duplicate", f"Representative selected frames resemble {a['id']}/{at['id']}; verify deliberate reuse.",
                            shot=b, take=bt, evidence={"other_shot": a["id"], "other_take": at["id"], "hash_distance": h, "color_distance": c})

    for offset in range(0, len(representatives), 25):
        subset = representatives[offset:offset + 25]
        name = f"assets/contact-sheet-{offset // 25 + 1:02}.png"
        sheet(out / name, [f for _, _, f in subset], cols=5)
        report["sheets"].append({"path": name, "shots": [s["id"] for s, _, _ in subset]})

    counts = Counter(f["severity"] for f in report["findings"])
    report["summary"] = {
        "shots": len(report["shots"]), "takes": sum(len(s["takes"]) for s in report["shots"]),
        "unique_decoded_paths": len(cache), "readable_takes": sum(not t["error"] for s in report["shots"] for t in s["takes"]),
        "samples": sum(len(t["samples"]) for s in report["shots"] for t in s["takes"]),
        "warnings": counts["warning"], "errors": counts["error"],
        "selected_with_findings": sum(
            bool(t["finding_codes"]) or any(f.get("shot") == s["id"] and not f.get("take") for f in report["findings"])
            for s in report["shots"] for t in s["takes"] if t["selected"]
        ),
        "finding_counts": dict(sorted(Counter(f["code"] for f in report["findings"]).items())),
    }
    return report
