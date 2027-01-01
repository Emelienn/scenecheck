"""Self-contained, printable HTML with relative local thumbnails and no network."""
from __future__ import annotations

from html import escape
from pathlib import Path
import base64
import json
import re


def e(v) -> str:
    return escape(str(v), quote=True)


CSS = """
:root{color-scheme:dark;--bg:#0e1420;--panel:#172234;--border:#30405a;--text:#e9f1fb;--muted:#a8b8ce;--accent:#74e4c4;--warn:#ffd08c;--bad:#ff9b9b}
*{box-sizing:border-box}body{background:var(--bg);color:var(--text);font:15px/1.6 system-ui,-apple-system,Segoe UI,sans-serif;margin:0}
main{width:min(1360px,100%);padding:24px clamp(16px,4vw,48px) 80px;margin:auto}h1,h2,h3,p{margin:0 0 .75rem}h1{font-size:clamp(2rem,4vw,3rem);line-height:1.2}
h2{font-size:1.2rem;letter-spacing:.03em}h3{font-size:1rem}a{color:var(--accent)}a:hover{text-decoration:none}a:focus-visible,button:focus-visible,input:focus-visible{outline:2px solid var(--accent)}
.hero{border-bottom:1px solid var(--border);padding:8px 0 24px}.eyebrow{font-size:.77rem;letter-spacing:.18em;color:var(--accent);font-weight:750;text-transform:uppercase}.muted{color:var(--muted)}
nav{display:flex;flex-wrap:wrap;gap:14px;margin:17px 0 0}nav a{text-decoration:none}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:24px 0}
.stat,.panel,.shot{border:1px solid var(--border);background:var(--panel);border-radius:14px;padding:15px}.stat strong{display:block;font-size:1.8rem;line-height:1.15}.stat span{color:var(--muted);font-size:.83rem}
.section{margin:28px 0}.notice{border-left:3px solid var(--accent);padding:12px 15px;background:#112824;margin:16px 0;color:#daeee9}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:14px}
.shot{margin:16px 0}.shot-header{display:flex;gap:8px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}.take{border:1px solid var(--border);border-radius:10px;overflow:hidden;padding:12px;background:#101a29}
.take.selected{border-color:var(--accent)}.panel,.take,.shot{min-width:0}.compare{border-top:1px solid var(--border);padding:10px 0;margin-top:12px}.compare figure{margin:8px 0}.compare img{width:100%;display:block;border:1px solid var(--border);border-radius:8px}.compare-labels{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;text-align:center;font-size:.75rem;color:var(--muted);overflow-wrap:anywhere}.compare-labels span:last-child{color:var(--warn)}.compare p{margin:6px 0}.tag{display:inline-block;border:1px solid var(--border);border-radius:5px;padding:1px 6px;font-size:.8rem;margin:0 3px 4px 0;overflow-wrap:anywhere}
.good{color:var(--accent)}.warn{color:var(--warn)}.bad{color:var(--bad)}.frame-strip{display:grid;grid-template-columns:repeat(auto-fit,minmax(60px,1fr));gap:7px;margin:10px 0}
.frame-strip figure{margin:0}.frame-strip img{display:block;width:100%;aspect-ratio:9/16;object-fit:contain;background:#090e17;border:1px solid #283951;border-radius:4px}
figcaption{font-size:.75rem;color:var(--muted);text-align:center}.meta{font-size:.83rem;color:var(--muted);overflow-wrap:anywhere}
.findings{padding-left:1.3rem}.findings li{margin:.45rem 0}.evidence{display:block;font-size:.75rem;font-family:ui-monospace,monospace;overflow-wrap:anywhere;color:var(--muted)}
.contact img{display:block;width:100%;max-width:760px;margin:12px auto;border:1px solid var(--border)}.contact figcaption{line-height:1.7}.controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:15px 0}
.controls input[type=search]{flex:1;min-width:190px;background:#0e1420;color:var(--text);border:1px solid var(--border);padding:9px 12px;border-radius:8px}.controls label{font-size:.9rem}.hidden{display:none!important}
details>summary{cursor:pointer;color:var(--accent)}table{width:100%;border-collapse:collapse;font-size:.82rem}th,td{text-align:left;padding:.4rem;border-bottom:1px solid var(--border);overflow-wrap:anywhere}
@media print{body{color:black;background:white;font-size:12px}.hero,.panel,.shot,.take,.stat{border:1px solid #aeb8bf!important;background:white;color:black}.muted,.meta,figcaption,.evidence,.eyebrow{color:#333}.notice{background:#eee;color:#222}a,.warn,.bad,.good,details>summary{color:black}.controls,nav{display:none}.hidden{display:block!important}.shot,.take,.contact{break-inside:avoid}.frame-strip{grid-template-columns:repeat(auto-fit,minmax(70px,1fr))}}
"""


def frames(samples) -> str:
    if not samples:
        return '<p class="meta bad">No decodable visual sample.</p>'
    return '<div class="frame-strip">' + "".join(
        f'<figure><a href="{e(s["thumbnail"])}"><img loading="lazy" src="{e(s["thumbnail"])}" alt="Sample at {s["time"]:.3f} seconds"></a><figcaption>{s["time"]:.3f}s</figcaption></figure>'
        for s in samples
    ) + "</div>"


def meta(m) -> str:
    if not m:
        return ""
    duration = f' · {m["duration"]:.3f}s' if m["duration"] is not None else ""
    fps = f' · {m["fps"]:.2f} fps' if m["fps"] else ""
    return f'<p class="meta">{m["width"]}×{m["height"]} · {e(m["kind"])}{duration}{fps} · {e(m["codec"])} · {m["file_bytes"]:,} bytes</p>'


def compare_strip(c: dict | None, label: str) -> str:
    if c is None:
        return ""
    return (f'<details class="compare"><summary>{e(label)}</summary>'
            f'<figure><div class="compare-labels"><span>{e(c["left_label"])}<br>{c["left_time"]:.3f}s</span>'
            f'<span>{e(c["right_label"])}<br>{c["right_time"]:.3f}s</span><span>Pixel changes</span></div>'
            f'<a href="{e(c["image"])}"><img loading="lazy" src="{e(c["image"])}" alt="Left and right thumbnails plus a relative unaligned pixel-difference heatmap"></a>'
            f'<figcaption>Changed pixels ≥ {c["pixel_delta_threshold"]}/255 in any RGB channel: {100*c["changed_fraction"]:.1f}%</figcaption></figure>'
            f'<p class="meta">Mean absolute RGB distance {c["pixel_distance"]:.3f} · dHash {c["hash_distance"]}/64 · Color {c["color_distance"]:.3f}</p>'
            '<p class="meta">Warm highlights mark changed coordinates. No registration/alignment or semantic recognition.</p></details>')


def window_note(w: dict | None) -> str:
    if not w or (not w["requested_start"] and w["requested_duration"] is None):
        return ""
    tail = f'–{w["end"]:.3f}s' if w["end"] is not None else ""
    text = " · requested window clipped to available source" if w["clipped"] else ""
    return f'<p class="meta">Inspected source: {w["start"]:.3f}{tail}{e(text)}</p>'


def finding(f) -> str:
    ev = f.get("evidence")
    evidence = f'<span class="evidence">{e(json.dumps(ev, ensure_ascii=False, sort_keys=True))}</span>' if ev else ""
    badge = '<strong class="bad">ERROR</strong>' if f["severity"] == "error" else '<strong class="warn">REVIEW</strong>'
    return f'<li>{badge} · {e(f["message"])}{evidence}</li>'


def render_html(r: dict) -> str:
    summary = r["summary"]
    metrics = [("Shots", "shots"), ("Takes", "takes"), ("Sampled frames", "samples"),
               ("Selected shots to review", "selected_with_findings"), ("Review flags", "warnings"), ("Errors", "errors")]
    stats = "".join(f'<div class="stat"><strong class="{("bad" if v == "errors" else "warn" if v in ("warnings", "selected_with_findings") else "")}">{summary[v]}</strong><span>{e(k)}</span></div>' for k, v in metrics)
    counts = "".join(f'<span class="tag">{e(code.replace("_", " "))} · {n}</span>' for code, n in summary["finding_counts"].items()) or '<span class="good">No configured checks flagged this report.</span>'
    groups = []
    for group in r["reference_groups"]:
        img_cards = []
        for ref in group["refs"]:
            error_html = '<p class="bad">' + e(ref["error"]) + '</p>' if ref["error"] else ""
            img_cards.append(f'<article class="take"><h3>{e(ref["path"])}</h3>{meta(ref["metadata"])}{frames(ref["samples"])}{error_html}</article>')
        imgs = "".join(img_cards)
        fs = "".join(finding(f) for f in r["findings"] if f.get("reference_group") == group["id"])
        expected = "".join(f'<span class="tag">{e(k)}: {e(v)}</span>' for k, v in group["expected"].items())
        groups.append(f'<section class="panel"><h3>{e(group["title"])} <span class="meta">· {e(group["id"])}</span></h3>{expected}<div class="grid">{imgs}</div><ul class="findings">{fs}</ul></section>')
    sheets = "".join(f'<figure class="contact"><a href="{e(s["path"])}"><img loading="lazy" src="{e(s["path"])}" alt="Selected shot contact sheet"></a><figcaption>Reading order (left to right, then down): {e(" → ".join(s["shots"]))}</figcaption></figure>' for s in r["sheets"])
    shots = []
    for shot in r["shots"]:
        sf = [x for x in r["findings"] if x.get("shot") == shot["id"]]
        shot_f = [x for x in sf if not x.get("take")]
        tags = "".join(f'<span class="tag">{e(k)}: {e(v)}</span>' for k, v in shot["continuity"].items())
        isflagged = bool(sf)
        take_html = []
        for take in shot["takes"]:
            tf = [x for x in sf if x.get("take") == take["id"]]
            fl = f'<ul class="findings">{"".join(finding(f) for f in tf)}</ul>' if tf else '<p class="meta good">No configured take-level flags</p>'
            ref_table = ""
            if take["reference_checks"]:
                rows = "".join(f'<tr><td>{c["time"]:.3f}s</td><td>{e(c["closest_reference"])}</td><td>{c["hash_distance"]}/64 {"✓" if c["closest_hash_pass"] else "×"}</td><td>{c["color_distance"]:.3f} {"✓" if c["closest_color_pass"] else "×"}</td><td>{"yes" if c["within_both_thresholds"] else "no"}</td></tr>' for c in take["reference_checks"])
                limits = r["settings"]
                ref_table = f'<details><summary>Reference distances</summary><table><thead><tr><th>At</th><th>Closest</th><th>dHash</th><th>Color</th><th>Match*</th></tr></thead><tbody>{rows}</tbody></table><p class="meta">✓ closest score passes: dHash &lt; {limits["reference_hash_min"]}, color &lt; {limits["reference_color_min"]}. * Any reference may satisfy both; closest is ranked by summed normalized distances.</p></details>'
            selection = '<span class="tag good">Selected</span>' if take["selected"] else '<span class="tag muted">Alternate</span>'
            comparisons = compare_strip(take["reference_comparison"], "Reference vs take · visual difference") + compare_strip(take["selected_comparison"], "Selected vs alternate · visual difference")
            take_html.append(f'<article class="take {"selected" if take["selected"] else ""}" data-alternate="{0 if take["selected"] else 1}"><h3>{e(take["id"])} {selection}</h3><p class="meta">{e(take["path"])}</p>{meta(take["metadata"])}{window_note(take["inspection"])}{frames(take["samples"])}<p class="meta">{e(take["note"])}</p>{fl}{ref_table}{comparisons}</article>')
        pairs = ""
        if shot["take_pairs"]:
            comparisons = "".join(f'<tr><td>{e(x["a"])}</td><td>{e(x["b"])}</td><td>{x["hash_distance"]}/64</td><td>{x["color_distance"]:.3f}</td></tr>' for x in shot["take_pairs"])
            pairs = f'<details><summary>Compare alternate middle samples</summary><table><thead><tr><th>Take A</th><th>Take B</th><th>dHash</th><th>Color</th></tr></thead><tbody>{comparisons}</tbody></table></details>'
        head = f'<span class="tag {"warn" if isflagged else "good"}">{len(sf)} flags</span>'
        cards = "".join(take_html)
        shotflags = f'<ul class="findings">{"".join(finding(f) for f in shot_f)}</ul>' if shot_f else ""
        tags += '<span class="tag good">Continuity break before shot</span>' if shot["break_before"] else ""
        shots.append(f'<article class="shot" data-flags="{int(isflagged)}"><div class="shot-header"><div><h2>{e(shot["id"])} · {e(shot["title"])}</h2><p class="meta">{e(shot["group"] or "No reference group")}</p></div>{head}</div>{tags}{shotflags}<div class="grid">{cards}</div>{pairs}</article>')
    limitations = "".join(f"<li>{e(x)}</li>" for x in r["limitations"])
    script = """<script>
const query=document.getElementById('search'), flags=document.getElementById('flagged'), selected=document.getElementById('selected');
function filter(){ const q=query.value.trim().toLowerCase(); let count=0; document.querySelectorAll('.shot').forEach(s=>{const show=(!flags.checked||s.dataset.flags==='1')&&(!q||s.textContent.toLowerCase().includes(q));s.classList.toggle('hidden',!show);if(show)count++; s.querySelectorAll('[data-alternate]').forEach(t=>t.classList.toggle('hidden',selected.checked&&t.dataset.alternate==='1'));}); document.getElementById('nshown').textContent=count+' shots shown'; } [query,flags,selected].forEach(el=>el.addEventListener('input',filter));filter();
</script>"""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'"><title>{e(r["title"])} · SceneCheck</title><style>{CSS}</style></head><body><main>
<header class="hero"><p class="eyebrow">SceneCheck / Review deck · {e(r["scenecheck_version"])}</p><h1>{e(r["title"])}</h1><p class="muted">Offline visual continuity, duplicate-frame and technical review. Human judgment stays in the loop.</p><nav aria-label="Report navigation"><a href="#summary">Summary</a><a href="#references">References</a><a href="#sheets">Contact sheets</a><a href="#shots">Shot review</a><a href="#method">Method and limitations</a><a href="report.json">JSON report</a></nav></header>
<section class="section" id="summary"><h2>Review dashboard</h2><div class="stats">{stats}</div><p>{counts}</p><p class="meta">Visual difference strips: {r["comparisons"]["generated"]} generated, {r["comparisons"]["skipped"]} skipped by configured limit.</p><div class="notice">A flag means “look at this”, not “this is wrong”. The tool does not recognize people, characters or story facts.</div></section>
<section class="section" id="references"><h2>Reference groups</h2><div class="grid">{"".join(groups) or '<p class="muted">No reference images declared.</p>'}</div></section>
<section class="section panel" id="sheets"><h2>Selected shot contact sheets</h2><p class="muted">One representative frame per selected take. Gray cells indicate unreadable media.</p>{sheets}</section>
<section class="section" id="shots"><h2>Shot review</h2><div class="controls"><input id="search" type="search" placeholder="Search shots, filenames, notes" aria-label="Search shots"><label><input id="flagged" type="checkbox"> Only flagged shots</label><label><input id="selected" type="checkbox"> Selected takes only</label><span class="meta" id="nshown" aria-live="polite"></span></div>{"".join(shots)}</section>
<section class="section panel" id="method"><h2>Method and limitations</h2><ul>{limitations}</ul><p class="muted">dHash: 0 = identical descriptor, 64 = maximum Hamming difference. Color: 0 = identical RGB-bin distributions, 1 = disjoint distributions. Neither metric measures identity or semantic similarity. Visual difference strips highlight unaligned pixel changes; look at the left/right sources before interpreting the heatmap.</p><details><summary>Effective settings</summary><p class="evidence">{e(json.dumps(r["settings"], ensure_ascii=False, sort_keys=True))}</p></details></section>
<footer class="muted">Generated locally. No accounts, AI subscriptions, network requests or cloud uploads. Review thumbnails may contain your private material; share only when intended.</footer></main>{script}</body></html>"""

def standalone_html(html: str, root: Path, *, max_bytes: int = 64_000_000) -> str:
    """Embed the report's generated local assets, not arbitrary manifest paths."""
    assets: dict[str, str] = {}
    raw_total = 0

    def datauri(path: str) -> str:
        nonlocal raw_total
        if path not in assets:
            p = root / path
            b = p.read_bytes()
            raw_total += len(b)
            if raw_total > max_bytes:
                raise ValueError("standalone report is too large; use the normal report folder")
            mime = "image/png" if path.endswith(".png") else "application/json"
            assets[path] = f"data:{mime};base64," + base64.b64encode(b).decode("ascii")
        return assets[path]

    # Only replace generated literal attribute paths. User text is already escaped.
    def replace(m):
        kind, path = m.group(1), m.group(2)
        data = datauri(path)
        # Image download links work even where top-level data-URL navigation is blocked.
        dl = f' download="{Path(path).name}"' if kind == "href" else ""
        return f'{kind}="{data}"{dl}'

    result = re.sub(r'(src|href)="(assets/[a-zA-Z0-9.-]+\.png|report\.json)"', replace, html)
    return result.replace("img-src 'self' file:", "img-src data:")
