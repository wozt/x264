#!/usr/bin/env python3
"""gen_report.py — build report.html from wupbench CSV results.

Usage:
    gen_report.py OUT.html IN.csv [IN.csv ...] [--threads N] [--frames N]
                  [--label TEXT] [--target-fps N]

Input CSV (from run_matrix.sh):
    build,scene,crf,kbps,pace,frames,fps,p99_ms,cpu_pct,mbit_s

Datasets are grouped by (build, pace). The build whose name contains
"base" is the reference; every other build is compared against it
(speedup xN and % improvement per cell).

When several rows share the same key the last one wins, so results can
be regenerated incrementally.
"""

import csv
import sys
import html
from collections import OrderedDict

SCENES = ["still", "desktop", "scroll", "motion", "noise", "video"]
TARGET_FPS = 60.0

PACE_LABELS = {0: "unthrottled (max fps)", 30: "locked 30 fps",
               60: "locked 60 fps"}
PACE_ORDER = [60, 30, 0]

# gradient stops: (fps/target ratio, (r,g,b))
STOPS = [(0.5, (248, 81, 73)),    # red
         (0.8, (210, 153, 34)),   # orange
         (1.2, (63, 185, 80))]    # green


def parse_args(argv):
    out, ins = None, []
    threads = frames = None
    label = ""
    target = TARGET_FPS
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--threads":
            threads = int(argv[i + 1]); i += 2
        elif a == "--frames":
            frames = int(argv[i + 1]); i += 2
        elif a == "--label":
            label = argv[i + 1]; i += 2
        elif a == "--target-fps":
            target = float(argv[i + 1]); i += 2
        elif out is None:
            out = a; i += 1
        else:
            ins.append(a); i += 1
    return out, ins, threads, frames, label, target


def load(path):
    rows = OrderedDict()
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if not r.get("scene"):
                continue
            key = (r.get("build") or "build", r["scene"], int(r["crf"]),
                   int(r["kbps"]), int(r["pace"]))
            rows[key] = {
                "fps": float(r["fps"]),
                "p99": float(r["p99_ms"]),
                "cpu": float(r["cpu_pct"]),
                "mbit": float(r["mbit_s"]),
                "n": int(r["frames"]),
            }
    return rows


def grad(fps, target):
    """green->orange->red color for a fps value vs target."""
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


def fmt_delta(opt, base):
    """×N (+P%) of opt vs base, or '—'."""
    if not opt or not base or base["fps"] <= 0:
        return None
    mult = opt["fps"] / base["fps"]
    pct = (mult - 1.0) * 100.0
    sign = "+" if pct >= 0 else ""
    return f"×{mult:.2f} ({sign}{pct:.0f}%)"


def cell_html(r, base_r, target):
    if r is None:
        return '<td class="pending">—</td>'
    color = css(grad(r["fps"], target))
    d = fmt_delta(r, base_r)
    sub = f'cpu {r["cpu"]:.0f}% · {r["mbit"]:.2f} Mb/s · p99 {r["p99"]:.0f} ms'
    if base_r:
        sub += f'<br>base {base_r["fps"]:.1f} fps'
    if d:
        cls = "ok" if r["fps"] >= base_r["fps"] else "bad"
        sub += f' · <span class="{cls}">{html.escape(d)}</span>'
    return (f'<td><div class="fps" style="color:{color}">'
            f'{r["fps"]:.1f}</div>'
            f'<div class="sub-m">{sub}</div></td>')


def main():
    out_path, paths, threads, frames, label, target = parse_args(sys.argv[1:])
    if not out_path or not paths:
        sys.stderr.write(__doc__)
        sys.exit(2)

    data = load_all(paths)

    builds = sorted({k[0] for k in data})
    base_build = next((b for b in builds if is_base(b)), None)
    opt_builds = [b for b in builds if b != base_build]
    paces = sorted({k[4] for k in data},
                   key=lambda p: (p != 0, -p))  # locked first, unthrottled last
    scenes = [s for s in SCENES if any(k[1] == s for k in data)] or sorted(
        {k[1] for k in data})
    crfs = sorted({k[2] for k in data})
    kbps = sorted({k[3] for k in data})

    def get(build, sc, c, k, p):
        return data.get((build, sc, c, k, p))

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
</style></head><body><main>""")

    A("<h1>WUP x264 encoder — Raspberry Pi 4 benchmark</h1>")
    A(('<div class="sub">Pipeline target: <b>capture 1280×720 @ 60 fps → '
       'scale → encode 854×480 @ 59.94 fps</b> I420, GamePad DRH bitstream, '
       '<code>veryfast+zerolatency</code>, CABAC, High profile.<br>'
       'Cell = sustained encode fps, colored green→orange→red vs the %dfps '
       'target; sub-line = CPU%%, bitrate, p99 latency, baseline fps and '
       'speedup (×N, %% vs baseline).</div>') % int(target))

    # legend with gradient
    A('<div class="legend"><span>fps scale:</span>')
    for i in range(11):
        t = 0.4 + i * 0.09
        A(f'<span><span class="swatch" style="background:{css(grad(t * target, target))}"></span>'
          f'{t * target:.0f}</span>')
    A('<span>target = %dfps</span></div>' % int(target))

    for pace in paces:
        plabel = PACE_LABELS.get(pace, f"locked {pace} fps")
        A(f"<h2>Submission lock: {html.escape(plabel)}</h2>")
        for ob in opt_builds or builds:
            if base_build and ob == base_build:
                continue
            A(f'<h3>Build: <code>{html.escape(ob)}</code>'
              + (f' vs <code>{html.escape(base_build)}</code>'
                 if base_build else "") + "</h3>")
            for s in scenes:
                A(f'<div class="card"><table><thead><tr><th>{s}</th>')
                for k in kbps:
                    A(f"<th>{k} kbps</th>")
                A("</tr></thead><tbody>")
                for c in crfs:
                    A(f'<tr><td class="scene">CRF {c}</td>')
                    for k in kbps:
                        r = get(ob, s, c, k, pace)
                        br = get(base_build, s, c, k, pace) if base_build else None
                        A(cell_html(r, br, target))
                    A("</tr>")
                A("</tbody></table></div>")

            # worst-scene pivot for this build+pace
            A('<div class="card"><table><thead><tr><th>CRF \\ kbps</th>')
            for k in kbps:
                A(f"<th>{k}</th>")
            A("</tr></thead><tbody>")
            for c in crfs:
                A(f'<tr><td class="scene">{c}</td>')
                for k in kbps:
                    vals = [get(ob, s, c, k, pace) for s in scenes]
                    vals = [v for v in vals if v]
                    if not vals:
                        A('<td class="pending">—</td>')
                        continue
                    w = min(v["fps"] for v in vals)
                    col = css(grad(w, target))
                    bvals = [get(base_build, s, c, k, pace) for s in scenes] \
                        if base_build else []
                    bvals = [v for v in bvals if v]
                    bw = min(v["fps"] for v in bvals) if bvals else None
                    d = fmt_delta({"fps": w}, {"fps": bw}) if bw else None
                    sub = f'<div class="sub-m">'
                    if bw:
                        sub += f'base {bw:.1f} · '
                    if d:
                        sub += html.escape(d)
                    sub += '</div>'
                    A(f'<td><div class="fps" style="color:{col}">{w:.1f}</div>{sub}</td>')
                A("</tr>")
            A("</tbody></table>")
            A('<div class="note">Each cell = worst scene fps for this '
              'configuration (the pipeline-limiting cell).</div></div>')

    # methodology
    meta = []
    if threads:
        meta.append(f"threads={threads}")
    if frames:
        meta.append(f"{frames} frames/scene")
    if label:
        meta.append(html.escape(label))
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

    A("""<div class="legend">
      <span><b>fps</b> sustained encode throughput (color = vs target)</span>
      <span><b>×N / %</b> speedup and improvement vs baseline build</span>
      <span><b>cpu%</b> process CPU during encode</span>
      <span><b>Mb/s</b> output bitrate</span>
      <span><b>p99 ms</b> submit→output latency, 99th percentile</span>
    </div></main></body></html>""")

    with open(out_path, "w") as f:
        f.write("\n".join(parts))
    print(f"wrote {out_path}: {len(data)} cells, builds={builds}, "
          f"paces={paces}, {len(scenes)} scenes x {len(crfs)} CRF x "
          f"{len(kbps)} kbps")


def load_all(paths):
    data = OrderedDict()
    for p in paths:
        data.update(load(p))
    return data


if __name__ == "__main__":
    main()
