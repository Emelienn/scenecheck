"""Compare two historical SceneCheck reports without reading their source media."""
from __future__ import annotations

from collections import defaultdict, Counter
from pathlib import Path
import json
import math
import re
import tempfile

from . import __version__
from .manifest import unique_keys
from .report import CSS, e

SHA = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")


class RevisionError(ValueError):
    pass


def fail(message: str) -> None:
    raise RevisionError(message)


def string(v, name, maximum=1000):
    if not isinstance(v, str) or not v or len(v) > maximum or any(ord(c) < 32 for c in v):
        fail(f"{name}: invalid text")
    return v


def identifier(v, name):
    v = string(v, name, 64)
    if not ID.fullmatch(v) or v.endswith("."):
        fail(f"{name}: invalid identifier")
    return v


def json_key(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def finite_float(v):
    x = float(v)
    if not math.isfinite(x):
        fail("non-finite number in report")
    return x


def parse_report(path: Path) -> dict:
    try:
        if path.stat().st_size > 32_000_000:
            fail("report exceeds 32 MB limit")
        raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys,
                         parse_constant=lambda v: fail(f"invalid numeric constant {v}"), parse_float=finite_float)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        fail(f"cannot read report: {exc}")
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != 1:
        fail("expected SceneCheck report schema_version 1")
    out = {"version": string(raw.get("scenecheck_version"), "scenecheck_version", 100),
           "title": string(raw.get("title"), "title", 300), "settings": raw.get("settings"),
           "shots": {}, "order": [], "findings": []}
    if not isinstance(out["settings"], dict) or len(out["settings"]) > 64:
        fail("report settings must be an object with at most 64 items")
    # Settings in generated schema v1 are scalar values. Reject unexpected nesting.
    if any(not isinstance(k, str) or len(k) > 100 or not isinstance(v, (str, bool, int, float, type(None)))
           or isinstance(v, str) and len(v) > 1000 for k, v in out["settings"].items()):
        fail("invalid settings")
    shots = raw.get("shots")
    if not isinstance(shots, list) or not 1 <= len(shots) <= 100:
        fail("report shots must be a list of 1–100 items")
    for n, s in enumerate(shots, 1):
        if not isinstance(s, dict):
            fail("shot must be an object")
        sid = identifier(s.get("id"), "shot id")
        if sid.casefold() in {key.casefold() for key in out["shots"]}:
            fail("duplicate shot id")
        takes = s.get("takes")
        selected = identifier(s.get("selected"), "selected take id")
        if not isinstance(takes, list) or not 1 <= len(takes) <= 12 or not all(isinstance(t, dict) for t in takes):
            fail("shot must contain 1–12 takes")
        take_ids = [identifier(t.get("id"), "take id") for t in takes]
        if len(set(x.casefold() for x in take_ids)) != len(take_ids) or selected not in take_ids:
            fail("take identifiers must be unique and selected take must exist")
        chosen = takes[take_ids.index(selected)]
        meta = chosen.get("metadata")
        if meta is not None and not isinstance(meta, dict):
            fail("invalid selected metadata")
        digest = meta.get("sha256") if meta else None
        if digest is not None and (not isinstance(digest, str) or not SHA.fullmatch(digest)):
            fail("invalid selected asset digest")
        duration = meta.get("duration") if meta else None
        if duration is not None and (type(duration) not in (int,float) or not 0 < duration <= 1e10):
            fail("invalid source duration")
        # v0.1 did not expose inspection; infer its full-source range for legacy comparisons.
        window = chosen.get("inspection")
        if window is None:
            start, end = 0.0, duration
        else:
            if not isinstance(window, dict):
                fail("invalid inspection window")
            start, end = window.get("start"), window.get("end")
            if type(start) not in (int,float) or not 0 <= start <= 1e10:
                fail("invalid inspection start")
            if end is not None and (type(end) not in (int,float) or not start <= end <= 1e10):
                fail("invalid inspection end")
        out["shots"][sid] = {"title": string(s.get("title"), "shot title", 300),
                              "position": n, "selected": selected,
                              "digest": digest if not chosen.get("error") else None,
                              "range": [start, end], "group": s.get("group"),
                              "continuity": s.get("continuity", {})}
        if out["shots"][sid]["group"] is not None:
            identifier(out["shots"][sid]["group"], "group id")
        continuity = out["shots"][sid]["continuity"]
        if not isinstance(continuity, dict) or len(continuity) > 24:
            fail("invalid continuity")
        for key, value in continuity.items():
            identifier(key, "continuity key")
            string(value, "continuity value", 300)
        out["order"].append(sid)
    findings = raw.get("findings")
    if not isinstance(findings, list) or len(findings) > 20_000:
        fail("invalid findings list")
    for f in findings:
        if not isinstance(f, dict) or f.get("severity") not in ("warning", "error"):
            fail("invalid finding")
        sf = {k: identifier(f[k], k) for k in ("shot", "take", "reference_group") if k in f}
        if "shot" in sf and sf["shot"] not in out["shots"]:
            fail("finding references an unknown shot")
        ev = f.get("evidence")
        if ev is not None:
            if not isinstance(ev, dict) or len(json_key(ev)) > 20_000:
                fail("invalid finding evidence")
        out["findings"].append({
            "code": identifier(f.get("code"), "finding code"), "severity": f["severity"],
            "message": string(f.get("message"), "finding message", 1500),
            **sf, **({"evidence": ev} if ev is not None else {}),
        })
    return out


def finding_key(f: dict) -> str:
    ev = f.get("evidence") or {}
    code, sev = f["code"], f["severity"]
    if code in ("duplicate_asset", "near_duplicate") and f.get("shot") and ev.get("other_shot"):
        # A reordered project can reverse the pair; preserve the same pair identity.
        pair = sorted([(f["shot"], f.get("take", "")), (ev.get("other_shot", ""), ev.get("other_take", ""))],
                      key=lambda x: json_key(x))
        return json_key([code, sev, pair])
    return json_key([code, sev, f.get("shot"), f.get("take"), f.get("reference_group"),
                     ev.get("field"), ev.get("previous_shot"),
                     f.get("message") if code == "reference_unreadable" else None])


def compare_findings(old: list[dict], new: list[dict]) -> dict:
    before, after = defaultdict(list), defaultdict(list)
    for f in old:
        before[finding_key(f)].append(f)
    for f in new:
        after[finding_key(f)].append(f)
    result = {"new": [], "no_longer_present": [], "persisting": [], "evidence_changed": []}
    for key in sorted(set(before) | set(after)):
        a, b = before[key], after[key]
        # Match byte-for-byte identical findings first to preserve multiplicities.
        by_exact = defaultdict(list)
        for f in b:
            by_exact[json_key(f)].append(f)
        rem_a = []
        for f in a:
            matches = by_exact[json_key(f)]
            if matches:
                result["persisting"].append(matches.pop())
            else:
                rem_a.append(f)
        rem_b = [f for k in sorted(by_exact) for f in by_exact[k]]
        count = min(len(rem_a), len(rem_b))
        for i in range(count):
            result["evidence_changed"].append({"before": rem_a[i], "after": rem_b[i]})
        result["no_longer_present"].extend(rem_a[count:])
        result["new"].extend(rem_b[count:])
    return result


def compare(old: dict, new: dict) -> dict:
    settings_changed = []
    for key in sorted(set(old["settings"]) | set(new["settings"])):
        a, b = old["settings"].get(key), new["settings"].get(key)
        if a != b or (key in old["settings"]) != (key in new["settings"]):
            settings_changed.append({"name": key, "before": a, "after": b,
                                     "before_present": key in old["settings"], "after_present": key in new["settings"]})
    shots = []
    for sid in new["order"] + [x for x in old["order"] if x not in new["shots"]]:
        a, b = old["shots"].get(sid), new["shots"].get(sid)
        row = {"id": sid, "title": (b or a)["title"], "before_position": a["position"] if a else None,
               "after_position": b["position"] if b else None, "before_take": a["selected"] if a else None,
               "after_take": b["selected"] if b else None,
               "before_range": a["range"] if a else None, "after_range": b["range"] if b else None}
        if not a:
            status = "added"
        elif not b:
            status = "removed"
        elif not a["digest"] or not b["digest"]:
            status = "unknown_source"
        elif a["digest"] != b["digest"]:
            status = "changed_source"
        elif a["range"] != b["range"]:
            status = "changed_range"
        else:
            status = "same_source"
        row["status"] = status
        row["selection_changed"] = bool(a and b and a["selected"] != b["selected"])
        row["order_changed"] = bool(a and b and a["position"] != b["position"])
        row["continuity_changed"] = bool(a and b and (a["group"], a["continuity"]) != (b["group"], b["continuity"]))
        shots.append(row)
    findings = compare_findings(old["findings"], new["findings"])
    counts = Counter(s["status"] for s in shots)
    return {
        "schema_version": 1, "scenecheck_version": __version__, "kind": "revision-comparison",
        "before": {"title": old["title"], "report_version": old["version"], "shots": len(old["shots"])},
        "after": {"title": new["title"], "report_version": new["version"], "shots": len(new["shots"])},
        "settings_changed": settings_changed, "versions_differ": old["version"] != new["version"],
        "shots": shots, "findings": findings,
        "summary": {
            "shots": dict(sorted(counts.items())),
            "selection_changed": sum(s["selection_changed"] for s in shots),
            "order_changed": sum(s["order_changed"] for s in shots),
            "continuity_changed": sum(s["continuity_changed"] for s in shots),
            "new_findings": len(findings["new"]), "new_errors": sum(f["severity"] == "error" for f in findings["new"]),
            "no_longer_present": len(findings["no_longer_present"]), "persisting": len(findings["persisting"]),
            "evidence_changed": len(findings["evidence_changed"]),
        },
        "note": "Shots are matched by stable ID; source equality requires equal selected asset SHA-256 and inspected source range. A finding no longer present is not proof of a fix. Different thresholds, versions, sampling, or media can change results.",
    }


def render_delta(d: dict) -> str:
    summary = d["summary"]
    metrics = [("New findings", summary["new_findings"]), ("New errors", summary["new_errors"]),
               ("No longer listed", summary["no_longer_present"]), ("Evidence changed", summary["evidence_changed"]),
               ("Same selected source", summary["shots"].get("same_source", 0)), ("Changed source/range", summary["shots"].get("changed_source", 0) + summary["shots"].get("changed_range", 0))]
    stats = "".join(f'<div class="stat"><strong>{n}</strong><span>{e(label)}</span></div>' for label, n in metrics)
    settings = "".join(f'<tr><td>{e(x["name"])}</td><td>{e(json_key(x["before"]) if x["before_present"] else "not reported")}</td><td>{e(json_key(x["after"]) if x["after_present"] else "not reported")}</td></tr>' for x in d["settings_changed"])
    config = ('<p class="warn">Report versions or settings differ; flag counts are not directly comparable without reviewing the method.</p>' if d["versions_differ"] or settings else '<p class="good">Versions and reported settings match.</p>')
    if settings:
        config += f'<table><thead><tr><th>Setting</th><th>Before</th><th>After</th></tr></thead><tbody>{settings}</tbody></table>'
    rows = []
    def side(x, prefix):
        position, take, rg = x[f"{prefix}_position"], x[f"{prefix}_take"], x[f"{prefix}_range"]
        if position is None:
            return "—"
        stop = f"{rg[1]:.3f}s" if rg[1] is not None else "end unknown/still"
        return f"{position} · {take} · {rg[0]:.3f}s – {stop}"
    for x in d["shots"]:
        changes = ", ".join(label for key, label in (("selection_changed", "selection"), ("order_changed", "position"), ("continuity_changed", "continuity tags")) if x[key]) or "—"
        rows.append(f'<tr><td><strong>{e(x["id"])}</strong><br>{e(x["title"])}</td><td>{e(x["status"].replace("_"," "))}</td><td>{e(side(x,"before"))}</td><td>{e(side(x,"after"))}</td><td>{e(changes)}</td></tr>')
    def item(f):
        where = " / ".join(f[k] for k in ("shot", "take", "reference_group") if k in f)
        css = "bad" if f["severity"] == "error" else "warn"
        ev = e(json_key(f.get("evidence", {})))
        return f'<li><strong class="{css}">{e(f["severity"])}</strong> · {e(f["code"])} · {e(where)}<br>{e(f["message"])}<span class="evidence">{ev}</span></li>'
    groups = []
    for key, title in (("new", "New findings"), ("no_longer_present", "No longer listed"), ("persisting", "Persisting identical findings")):
        items = d["findings"][key]
        groups.append(f'<details class="panel" {"open" if key != "persisting" else ""}><summary>{e(title)} ({len(items)})</summary><ul class="findings">{"".join(item(f) for f in items) or "<li>None</li>"}</ul></details>')
    changed = d["findings"]["evidence_changed"]
    pairs = "".join(f'<li>Before<ul>{item(x["before"])}</ul>After<ul>{item(x["after"])}</ul></li>' for x in changed)
    groups.append(f'<details class="panel"><summary>Same finding identity, evidence changed ({len(changed)})</summary><ul>{pairs or "<li>None</li>"}</ul></details>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>SceneCheck · Revision comparison</title><style>{CSS}.scroll{{overflow-x:auto}}.scroll table{{min-width:620px}}details.panel{{margin:10px 0}}</style></head><body><main>
<header class="hero"><p class="eyebrow">SceneCheck / Revision comparison · {e(d["scenecheck_version"])}</p><h1>{e(d["before"]["title"])} → {e(d["after"]["title"])}</h1><p class="muted">Before {e(d["before"]["report_version"])} · After {e(d["after"]["report_version"])}<br>Local JSON reports only, no source frames copied.</p><nav><a href="#shots">Shot changes</a><a href="#settings">Settings</a><a href="#findings">Findings</a><a href="delta.json">JSON</a></nav></header><div class="stats">{stats}</div><div class="notice">{e(d["note"])}</div>
<section class="section panel" id="settings"><h2>Comparison context</h2>{config}</section>
<section class="section panel" id="shots"><h2>Selected source changes by shot ID</h2><div class="scroll"><table><thead><tr><th>Shot</th><th>Source status</th><th>Before (order, take, range)</th><th>After</th><th>Other changes</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>
<section class="section" id="findings"><h2>Findings between revisions</h2>{"".join(groups)}</section><footer class="muted">A comparison does not certify continuity; review both generated reports and footage before publication.</footer></main></body></html>"""


def compare_files(before: Path, after: Path, out: Path) -> dict:
    old, new = parse_report(before), parse_report(after)
    result = compare(old, new)
    out = out.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        fail("output must be a new directory or an empty directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".scenecheck-diff-", dir=out.parent) as temp:
        staging = Path(temp) / "delta"
        staging.mkdir()
        (staging / "delta.json").write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        (staging / "index.html").write_text(render_delta(result), encoding="utf-8")
        if out.exists():
            out.rmdir()
        staging.rename(out)
    return result
