#!/usr/bin/env python3
"""gen_report.py — build report.html from wupbench CSV results.

Usage:
    gen_report.py OUT.html IN.csv [IN.csv ...] [--threads N] [--frames N]
                  [--label TEXT] [--target-fps N] [--matrix-threads N]

Input CSV (from run_matrix.sh):
    build,scene,crf,kbps,pace,threads,frames,fps,p99_ms,cpu_pct,mbit_s

Datasets are grouped by (build, pace, threads). Rows whose threads value
equals --matrix-threads (default 4) form the CRF x kbps matrices; other
thread counts feed the thread-scaling section. The build whose name
contains "base" is the reference; other builds get xN / % deltas.

Layout: Overview (verdict stats + key charts) / Matrices (per-scene
CRF x kbps, build selector) / Threads (scaling tables + charts) /
Raw data (full CSV dump).

Reference convention: freeze the validated dataset under
results/reference/ and add new optimization runs as new CSVs — they
appear automatically as additional build series.
"""

import csv
import sys
import html
from collections import OrderedDict

SCENES = ["still", "desktop", "scroll", "motion", "noise", "video"]
TARGET_FPS = 60.0

PACE_LABELS = {0: "unthrottled", 30: "locked 30 fps", 60: "locked 60 fps"}
PACE_ORDER = {60: 0, 30: 1, 0: 2}  # locked 60, locked 30, unthrottled

# gradient stops: (fps/target ratio, (r,g,b)) — green is best
STOPS = [(0.4, (248, 81, 73)),    # red
         (0.7, (210, 153, 34)),   # orange
         (1.0, (63, 185, 80))]    # green
BUILD_COLORS = ["#4da3ff", "#a371f7", "#3fb950", "#f778ba", "#ffa657",
                "#79c0ff", "#d2a8ff"]


def parse_args(argv):
    out, ins = None, []
    threads = frames = matrix_threads = None
    label = ""
    target = TARGET_FPS
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--threads":
            threads = int(argv[i + 1]); i += 2
        elif a == "--frames":
            frames = int(argv[i + 1]); i += 2
        elif a == "--matrix-threads":
            matrix_threads = int(argv[i + 1]); i += 2
        elif a == "--label":
            label = argv[i + 1]; i += 2
        elif a == "--target-fps":
            target = float(argv[i + 1]); i += 2
        elif out is None:
            out = a; i += 1
        else:
            ins.append(a); i += 1
    return out, ins, threads, frames, matrix_threads, label, target


def load(path):
    rows = OrderedDict()
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if not r.get("scene"):
                continue
            rows[(r.get("build") or "build", int(r.get("threads") or 4),
                  r["scene"], int(r["crf"]), int(r["kbps"]),
                  int(r["pace"]))] = {
                "fps": float(r["fps"]), "p99": float(r["p99_ms"]),
                "cpu": float(r["cpu_pct"]), "mbit": float(r["mbit_s"]),
                "n": int(r["frames"]),
            }
    return rows


def grad(fps, target):
    r = fps / target
    if r <= STOPS[0][0]:
        return STOPS[0][1]
    if r >= STOPS[-1][0]:
        return STOPS[-1][1]
    for (r0, c0), (r1, c1) in zip(STOPS, STOPS[1:]):
        if r0 <= r <= r1:
            t = (r - r0) / (r1 - r0)
            return tuple(round(c0[i] + (c1[i] - c0[i]) * t) for i in range(3))
    return STOPS[-1][1]


def css(rgb):
    return "#%02x%02x%02x" % rgb


def is_base(build):
    return "base" in build.lower()


def fmt_delta(opt_fps, base_fps):
    if not opt_fps or not base_fps or base_fps <= 0:
        return None
    mult = opt_fps / base_fps
    pct = (mult - 1.0) * 100.0
    sign = "+" if pct >= 0 else ""
    return f"×{mult:.2f} ({sign}{pct:.0f}%)"


def cell_html(r, base_r, target):
    if r is None:
        return '<td class="pending">—</td>'
    color = css(grad(r["fps"], target))
    sub = f'cpu {r["cpu"]:.0f}% · {r["mbit"]:.2f} Mb/s · p99 {r["p99"]:.0f} ms'
    d = None
    if base_r:
        sub += f'<br>base {base_r["fps"]:.1f} fps'
        d = fmt_delta(r["fps"], base_r["fps"])
    if d:
        cls = "ok" if r["fps"] >= base_r["fps"] else "bad"
        sub += f' · <span class="{cls}">{html.escape(d)}</span>'
    return (f'<td><div class="fps" style="color:{color}">{r["fps"]:.1f}</div>'
            f'<div class="sub-m">{sub}</div></td>')


# ---------------- SVG charts ----------------

def svg_open(w, h):
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" '
            f'preserveAspectRatio="xMidYMid meet" '
            f'style="background:#0b0d10;border:1px solid #2a2f3a;'
            f'border-radius:8px;display:block">')


def bar_chart(series, target, w=560, h=200, ylabel="fps"):
    """series: {label: value}."""
    pad_l, pad_b, pad_t = 46, 34, 14
    iw, ih = w - pad_l - 10, h - pad_b - pad_t
    vmax = max([target * 1.3] + list(series.values()))
    n = len(series)
    bw = iw / max(n, 1) * 0.7
    out = [svg_open(w, h)]
    for i in range(5):
        v = vmax * i / 4
        y = pad_t + ih - ih * i / 4
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w-10}" y2="{y:.1f}" '
                   f'stroke="#2a2f3a"/>')
        out.append(f'<text x="{pad_l-6}" y="{y+4:.1f}" fill="#9aa3b2" '
                   f'font-size="10" text-anchor="end">{v:.0f}</text>')
    ty = pad_t + ih - ih * target / vmax
    out.append(f'<line x1="{pad_l}" y1="{ty:.1f}" x2="{w-10}" y2="{ty:.1f}" '
               f'stroke="#d29922" stroke-width="1.5" stroke-dasharray="6,4"/>')
    for i, (lab, val) in enumerate(series.items()):
        x = pad_l + iw * (i + 0.15) / n
        bh = ih * val / vmax
        y = pad_t + ih - bh
        col = css(grad(val, target))
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" '
                   f'height="{bh:.1f}" fill="{col}" rx="3">'
                   f'<title>{html.escape(lab)}: {val:.1f} {ylabel}</title></rect>')
        out.append(f'<text x="{x+bw/2:.1f}" y="{h-8}" fill="#9aa3b2" '
                   f'font-size="10" text-anchor="middle" '
                   f'transform="rotate(-25 {x+bw/2:.1f} {h-8})">'
                   f'{html.escape(lab)}</text>')
        out.append(f'<text x="{x+bw/2:.1f}" y="{y-4:.1f}" fill="#e6e9ef" '
                   f'font-size="10" text-anchor="middle">{val:.0f}</text>')
    out.append("</svg>")
    return "".join(out)


def line_chart(series, target, w=560, h=220):
    """series: {label: [(x, y), ...]}"""
    pad_l, pad_b, pad_t = 46, 30, 14
    iw, ih = w - pad_l - 14, h - pad_b - pad_t
    xs = sorted({x for pts in series.values() for x, _ in pts})
    ys = [y for pts in series.values() for _, y in pts] + [target]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = 0, max(ys) * 1.1

    def X(x): return pad_l + iw * (x - xmin) / max(xmax - xmin, 1)
    def Y(y): return pad_t + ih - ih * y / ymax

    out = [svg_open(w, h)]
    for i in range(5):
        v = ymax * i / 4
        y = Y(v)
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w-14}" y2="{y:.1f}" '
                   f'stroke="#2a2f3a"/>')
        out.append(f'<text x="{pad_l-6}" y="{y+4:.1f}" fill="#9aa3b2" '
                   f'font-size="10" text-anchor="end">{v:.0f}</text>')
    ty = Y(target)
    out.append(f'<line x1="{pad_l}" y1="{ty:.1f}" x2="{w-14}" y2="{ty:.1f}" '
               f'stroke="#d29922" stroke-width="1.5" stroke-dasharray="6,4"/>')
    for x in xs:
        out.append(f'<text x="{X(x):.1f}" y="{h-10}" fill="#9aa3b2" '
                   f'font-size="10" text-anchor="middle">t{x}</text>')
    for si, (lab, pts) in enumerate(series.items()):
        col = BUILD_COLORS[si % len(BUILD_COLORS)]
        pts = sorted(pts)
        d = " ".join(f'{X(x):.1f},{Y(y):.1f}' for x, y in pts)
        out.append(f'<polyline points="{d}" fill="none" stroke="{col}" '
                   f'stroke-width="2"/>')
        for x, y in pts:
            out.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="3" '
                       f'fill="{col}"><title>{html.escape(lab)} t{x}: '
                       f'{y:.1f} fps</title></circle>')
    lx = pad_l
    for si, lab in enumerate(series):
        col = BUILD_COLORS[si % len(BUILD_COLORS)]
        out.append(f'<rect x="{lx}" y="{h-24}" width="10" height="10" '
                   f'fill="{col}" rx="2"/>')
        out.append(f'<text x="{lx+14}" y="{h-15}" fill="#e6e9ef" '
                   f'font-size="11">{html.escape(lab)}</text>')
        lx += 14 + 7 * len(lab) + 22
    out.append("</svg>")
    return "".join(out)


def main():
    out_path, paths, threads, frames, mthreads, label, target = \
        parse_args(sys.argv[1:])
    if not out_path or not paths:
        sys.stderr.write(__doc__)
        sys.exit(2)
    mt = mthreads or threads or 4

    data = OrderedDict()
    for p in paths:
        data.update(load(p))

    builds = sorted({k[0] for k in data})
    base_build = next((b for b in builds if is_base(b)), None)
    opt_builds = [b for b in builds if b != base_build] or builds
    paces = sorted({k[5] for k in data}, key=lambda p: PACE_ORDER.get(p, 9))
    scenes = [s for s in SCENES if any(k[2] == s for k in data)] or sorted(
        {k[2] for k in data})
    crfs = sorted({k[3] for k in data})
    kbps = sorted({k[4] for k in data})
    all_threads = sorted({k[1] for k in data})

    def get(b, t, s, c, k, p):
        return data.get((b, t, s, c, k, p))

    def cells_for(b, s, c, k, p):
        vals = [get(b, t, s, c, k, p) for t in all_threads]
        return [v for v in vals if v]

    def mean_fps(b, t, s, c, k, p):
        vals = [get(b, t, s, cc, kk, p)
                for cc in crfs for kk in kbps]
        vals = [v["fps"] for v in vals if v]
        return sum(vals) / len(vals) if vals else None

    parts = []
    A = parts.append
    A("""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>WUP x264 encoder — Pi 4 benchmark</title>
<style>
  :root{--bg:#0f1115;--panel:#171a21;--border:#2a2f3a;--fg:#e6e9ef;
        --dim:#9aa3b2;--accent:#4da3ff;--good:#3fb950;--warn:#d29922;--bad:#f85149;}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);
       font:14px/1.5 -apple-system,"Segoe UI",Roboto,sans-serif}
  main{max-width:1240px;margin:0 auto;padding:24px 20px 60px}
  h1{font-size:20px;margin:0 0 4px}
  h2{font-size:15px;color:var(--dim);font-weight:600;margin:28px 0 10px;
     text-transform:uppercase;letter-spacing:.06em}
  h3{font-size:13px;color:var(--dim);margin:18px 0 8px;font-weight:600}
  .sub{color:var(--dim);margin-bottom:20px}
  .card{background:var(--panel);border:1px solid var(--border);
        border-radius:10px;padding:16px 18px;margin-bottom:16px;overflow-x:auto}
  table{border-collapse:collapse}
  th,td{padding:8px 10px;text-align:right;border-bottom:1px solid var(--border)}
  th:first-child,td:first-child{text-align:left}
  thead th{color:var(--dim);font-weight:600;font-size:12px;
           text-transform:uppercase;letter-spacing:.05em}
  tbody tr:last-child td{border-bottom:none}
  td.scene{font-weight:600}
  .fps{font-variant-numeric:tabular-nums;font-weight:700}
  .sub-m{color:var(--dim);font-size:12px;font-variant-numeric:tabular-nums}
  .ok{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}
  .pending{color:var(--dim);font-style:italic}
  code{background:#0b0d10;border:1px solid var(--border);border-radius:4px;
       padding:1px 5px;font-size:12px}
  .note{color:var(--dim);font-size:12px;margin-top:8px}
  .legend{display:flex;gap:18px;flex-wrap:wrap;margin:10px 0 0;
          color:var(--dim);font-size:12px}
  .legend b{color:var(--fg)}
  .swatch{display:inline-block;width:10px;height:10px;border-radius:2px;
          vertical-align:-1px;margin-right:4px}
  .tabs{display:flex;gap:6px;margin:18px 0 0;flex-wrap:wrap}
  .tab{padding:8px 18px;border:1px solid var(--border);border-bottom:none;
       border-radius:8px 8px 0 0;background:var(--panel);color:var(--dim);
       cursor:pointer;font-size:13px}
  .tab.active{color:var(--fg);background:#1d222c;border-color:var(--accent)}
  .pane{display:none}
  .pane.active{display:block}
  .stat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));
             gap:12px;margin-bottom:8px}
  .stat{background:#0b0d10;border:1px solid var(--border);border-radius:8px;
        padding:12px 14px}
  .stat .k{color:var(--dim);font-size:11px;text-transform:uppercase;
           letter-spacing:.05em}
  .stat .v{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums}
  .stat .s{color:var(--dim);font-size:11px}
  .chart-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}
  @media(max-width:900px){.chart-grid{grid-template-columns:1fr}}
  .buildsel{margin:6px 0 14px;font-size:13px;color:var(--dim)}
  .buildsel select{background:#0b0d10;color:var(--fg);
                   border:1px solid var(--border);border-radius:6px;
                   padding:4px 8px;font-size:13px}
</style></head><body><main>""")

    A("<h1>WUP x264 encoder — Raspberry Pi 4 benchmark</h1>")
    A(('<div class="sub">Pipeline target: <b>capture 1280×720 @ 60 fps → '
       'scale → encode 854×480 @ 59.94 fps</b> I420, GamePad DRH bitstream, '
       '<code>veryfast+zerolatency</code>, CABAC, High profile.<br>'
       'Cell = sustained encode fps, colored green→orange→red vs the %dfps '
       'target; sub-line = CPU%%, bitrate, p99 latency, baseline fps and '
       'speedup (×N, %% vs baseline). Builds: %s.</div>')
      % (int(target), html.escape(", ".join(builds))))

    A('<div class="legend"><span>fps scale:</span>')
    for i in range(11):
        t = 0.4 + i * 0.09
        A(f'<span><span class="swatch" style="background:'
          f'{css(grad(t * target, target))}"></span>{t * target:.0f}</span>')
    A(f'<span>target = {target:.0f} fps</span></div>')

    A('<div class="tabs">'
      '<div class="tab active" data-pane="overview" onclick="wupTab(this)">Overview</div>'
      '<div class="tab" data-pane="matrices" onclick="wupTab(this)">Matrices</div>'
      '<div class="tab" data-pane="threads" onclick="wupTab(this)">Thread scaling</div>'
      '<div class="tab" data-pane="raw" onclick="wupTab(this)">Raw data</div>'
      '</div>')

    # ================= OVERVIEW =================
    A('<div class="pane active" id="pane-overview">')
    A("<h2>Verdict per configuration</h2>")
    for pace in paces:
        plabel = PACE_LABELS.get(pace, f"locked {pace} fps")
        A(f"<h3>{html.escape(plabel)} — threads={mt}</h3><div class='stat-grid'>")
        for b in builds:
            vals = []
            for s in scenes:
                for c in crfs:
                    for k in kbps:
                        r = get(b, mt, s, c, k, pace)
                        if r:
                            vals.append(r["fps"])
            if not vals:
                continue
            mean = sum(vals) / len(vals)
            mn = min(vals)
            ok = sum(1 for v in vals if v >= target)
            col = css(grad(mn, target))
            A(f'<div class="stat"><div class="k">{html.escape(b)}</div>'
              f'<div class="v" style="color:{col}">{mn:.1f}</div>'
              f'<div class="s">worst fps · mean {mean:.1f} · '
              f'{ok}/{len(vals)} configs ≥ {target:.0f}</div></div>')
        A("</div>")

    # key charts: thread scaling (unthrottled) + worst-scene per build/pace
    A("<h2>Key charts</h2><div class='chart-grid'>")
    # thread scaling, mean over all configs per scene
    series = OrderedDict()
    for b in builds:
        pts = []
        for t in all_threads:
            vals = [get(b, t, s, c, k, 0)["fps"]
                    for s in scenes for c in crfs for k in kbps
                    if get(b, t, s, c, k, 0)]
            if vals:
                pts.append((t, sum(vals) / len(vals)))
        if pts:
            series[b] = pts
    if len(series) > 1:
        A('<div class="card"><h3 style="margin-top:0">Mean fps vs threads '
          '(unthrottled, all scenes/configs)</h3>' + line_chart(series, target)
          + "</div>")
    # worst-scene fps per build per pace
    for pace in paces:
        plabel = PACE_LABELS.get(pace, f"locked {pace} fps")
        s2 = OrderedDict()
        for b in builds:
            vals = []
            for s in scenes:
                for c in crfs:
                    for k in kbps:
                        r = get(b, mt, s, c, k, pace)
                        if r:
                            vals.append(r["fps"])
            if vals:
                s2[f"{b} · {plabel}"] = min(vals)
        if s2:
            A(f'<div class="card"><h3 style="margin-top:0">Worst-case fps — '
              f'{html.escape(plabel)}</h3>' + bar_chart(s2, target)
              + "</div>")
    A("</div></div>")  # chart-grid + pane-overview

    # ================= MATRICES =================
    A('<div class="pane" id="pane-matrices">')
    # build selector (JS shows one build's matrices at a time)
    if len(opt_builds) > 1:
        A('<div class="buildsel">Build: <select id="buildsel" '
          'onchange="wupBuild(this.value)">')
        for ob in opt_builds:
            A(f'<option value="{html.escape(ob)}">{html.escape(ob)}</option>')
        A("</select></div>")
    for bi, ob in enumerate(opt_builds):
        disp = "block" if bi == 0 else "none"
        A(f'<div class="buildpane" data-build="{html.escape(ob)}" '
          f'style="display:{disp}">')
        A(f'<h3>Build <code>{html.escape(ob)}</code>'
          + (f' vs <code>{html.escape(base_build)}</code>'
             if base_build else "") + "</h3>")
        for pace in paces:
            plabel = PACE_LABELS.get(pace, f"locked {pace} fps")
            A(f"<h2>Matrices — {html.escape(plabel)} (threads={mt})</h2>")
            for s in scenes:
                A(f'<div class="card"><table><thead><tr><th>{s}</th>')
                for k in kbps:
                    A(f"<th>{k} kbps</th>")
                A("</tr></thead><tbody>")
                for c in crfs:
                    A(f'<tr><td class="scene">CRF {c}</td>')
                    for k in kbps:
                        r = get(ob, mt, s, c, k, pace)
                        br = get(base_build, mt, s, c, k, pace) \
                            if base_build else None
                        A(cell_html(r, br, target))
                    A("</tr>")
                A("</tbody></table></div>")

            # worst-scene pivot
            A('<div class="card"><table><thead><tr><th>CRF \\ kbps</th>')
            for k in kbps:
                A(f"<th>{k}</th>")
            A("</tr></thead><tbody>")
            for c in crfs:
                A(f'<tr><td class="scene">{c}</td>')
                for k in kbps:
                    vals = [get(ob, mt, s, c, k, pace) for s in scenes]
                    vals = [v for v in vals if v]
                    if not vals:
                        A('<td class="pending">—</td>')
                        continue
                    w = min(v["fps"] for v in vals)
                    col = css(grad(w, target))
                    bvals = [get(base_build, mt, s, c, k, pace)
                             for s in scenes] if base_build else []
                    bvals = [v for v in bvals if v]
                    bw = min(v["fps"] for v in bvals) if bvals else None
                    d = fmt_delta(w, bw) if bw else None
                    sub = '<div class="sub-m">'
                    if bw:
                        sub += f'base {bw:.1f} · '
                    if d:
                        sub += html.escape(d)
                    sub += '</div>'
                    A(f'<td><div class="fps" style="color:{col}">{w:.1f}</div>'
                      f'{sub}</td>')
                A("</tr>")
            A("</tbody></table>")
            A('<div class="note">Each cell = worst scene fps for this '
              'configuration (the pipeline-limiting cell).</div></div>')
        A("</div>")  # buildpane
    A("</div>")  # pane-matrices

    # ================= THREAD SCALING =================
    A('<div class="pane" id="pane-threads"><h2>Thread scaling</h2>')
    A('<div class="chart-grid">')
    for pace in paces:
        plabel = PACE_LABELS.get(pace, f"locked {pace} fps")
        # per-scene line charts
        for s in scenes:
            A('<div class="card">')
            A(f"<h3 style='margin-top:0'>{s} — mean fps vs threads · "
              f'{html.escape(plabel)}</h3>')
            series = OrderedDict()
            for b in builds:
                pts = []
                for t in all_threads:
                    m = mean_fps(b, t, s, None, None, pace) \
                        if False else None
                    vals = [get(b, t, s, c, k, pace)
                            for c in crfs for k in kbps]
                    vals = [v["fps"] for v in vals if v]
                    if vals:
                        pts.append((t, sum(vals) / len(vals)))
                if pts:
                    series[b] = pts
            if series:
                A(line_chart(series, target))
            A("</div>")
    A("</div>")

    # detail tables: mean fps per (build, threads) per scene per pace
    for pace in paces:
        plabel = PACE_LABELS.get(pace, f"locked {pace} fps")
        A(f"<h2>Mean fps detail — {html.escape(plabel)}</h2>")
        for s in scenes:
            A(f'<div class="card"><table><thead><tr><th>{s} — mean fps '
              '(all CRF×kbps)</th>')
            for b in builds:
                for t in all_threads:
                    A(f"<th>{html.escape(b)} t{t}</th>")
            A("</tr></thead><tbody><tr>")
            for b in builds:
                for t in all_threads:
                    vals = [get(b, t, s, c, k, pace)
                            for c in crfs for k in kbps]
                    vals = [v["fps"] for v in vals if v]
                    if not vals:
                        A('<td class="pending">—</td>')
                        continue
                    m = sum(vals) / len(vals)
                    A(f'<td><div class="fps" style="color:'
                      f'{css(grad(m, target))}">{m:.1f}</div></td>')
            A("</tr></tbody></table></div>")
    A("</div>")  # pane-threads

    # ================= RAW DATA =================
    A('<div class="pane" id="pane-raw"><div class="card">')
    A("<h3 style='margin-top:0'>All measurements</h3>")
    A("<table><thead><tr><th>build</th><th>threads</th><th>scene</th>"
      "<th>crf</th><th>kbps</th><th>pace</th><th>frames</th><th>fps</th>"
      "<th>p99 ms</th><th>cpu%</th><th>Mb/s</th></tr></thead><tbody>")
    for (b, t, s, c, k, p), r in sorted(data.items()):
        A(f"<tr><td>{html.escape(b)}</td><td>{t}</td><td>{s}</td>"
          f"<td>{c}</td><td>{k}</td><td>{p}</td><td>{r['n']}</td>"
          f"<td>{r['fps']:.2f}</td><td>{r['p99']:.1f}</td>"
          f"<td>{r['cpu']:.0f}</td><td>{r['mbit']:.2f}</td></tr>")
    A("</tbody></table>")
    A('<div class="note">Source CSVs are kept under '
      '<code>tools/wupbench/results/</code>. Convention: the validated '
      'dataset is the reference — freeze it (e.g. results/reference/) and '
      'add each new optimization as a new build name; it appears here '
      'automatically with ×N / % deltas vs the baseline build.</div>')
    A("</div></div>")

    # methodology + tab js
    meta = []
    if threads:
        meta.append(f"threads={threads}")
    if frames:
        meta.append(f"{frames} frames/scene")
    if label:
        meta.append(html.escape(label))
    if all_threads:
        meta.append("thread counts: " + ",".join(f"t{t}" for t in all_threads))
    A('<h2>Methodology</h2><div class="card sub" style="font-size:13px">')
    A("Generated by <code>tools/wupbench/gen_report.py</code> from "
      "<code>run_matrix.sh</code> CSV output — do not edit cells by hand, "
      "re-run the bench instead.")
    if meta:
        A(" Run: " + " · ".join(meta) + ".")
    A("<br>Scenes are pre-generated I420 dumps (<code>WUPBENCH_DUMP</code>/"
      "<code>WUPBENCH_LOAD</code>) so timing contains encoder work only. "
      "Wall time is sampled after <code>x264_encoder_close</code> drains "
      "the frame-thread workers. A fps lock paces submissions in real "
      "time — achieved fps below the lock means the encoder cannot "
      "sustain it.")
    A("<br><br>Encoder-only numbers: on the live Pi the same SoC also runs "
      "KMS/EGL capture (~10–25 ms/frame), the UDP sender and the attached "
      "thin client's decode. Sustained 60 fps end-to-end requires encoder "
      "headroom plus capture staying under budget.")
    A("</div>")

    A("""<script>
function wupTab(el){
  document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
  document.querySelectorAll('.pane').forEach(p=>p.classList.remove('active'));
  el.classList.add('active');
  document.getElementById('pane-'+el.dataset.pane).classList.add('active');
}
function wupBuild(v){
  document.querySelectorAll('.buildpane').forEach(p=>{
    p.style.display = (p.dataset.build===v)?'block':'none';
  });
}
</script>
<div class="legend">
  <span><b>fps</b> sustained encode throughput (color = vs target)</span>
  <span><b>×N / %</b> speedup and improvement vs baseline build</span>
  <span><b>cpu%</b> process CPU during encode</span>
  <span><b>Mb/s</b> output bitrate</span>
  <span><b>p99 ms</b> submit→output latency, 99th percentile</span>
</div></main></body></html>""")

    with open(out_path, "w") as f:
        f.write("\n".join(parts))
    print(f"wrote {out_path}: {len(data)} cells, builds={builds}, "
          f"paces={paces}, threads={all_threads}, {len(scenes)} scenes x "
          f"{len(crfs)} CRF x {len(kbps)} kbps")


if __name__ == "__main__":
    main()
