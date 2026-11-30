#!/usr/bin/env python3
"""gen_report.py — build report.html from wupbench CSV results.

Usage:
    gen_report.py OUT.html IN.csv [IN.csv ...] [--threads N] [--frames N]
                  [--label TEXT] [--target-fps N]

Input CSV (from run_matrix.sh):
    scene,crf,kbps,frames,fps,p99_ms,cpu_pct,mbit_s

When several files/rows share (scene,crf,kbps) the last row wins, so
results can be regenerated incrementally.
"""

import csv
import sys
import html
from collections import OrderedDict

SCENES = ["still", "desktop", "scroll", "motion", "noise", "video"]
TARGET_FPS = 60.0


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
            key = (r["scene"], int(r["crf"]), int(r["kbps"]))
            rows[key] = {
                "fps": float(r["fps"]),
                "p99": float(r["p99_ms"]),
                "cpu": float(r["cpu_pct"]),
                "mbit": float(r["mbit_s"]),
                "n": int(r["frames"]),
            }
    return rows


def cls(v, target):
    if v >= target:
        return "ok"
    if v >= target * 0.75:
        return "warn"
    return "bad"


def cell(r, target):
    if r is None:
        return '<td class="pending">—</td>'
    c = cls(r["fps"], target)
    return (
        f'<td><div class="fps {c}">{r["fps"]:.1f}</div>'
        f'<div class="sub-m">cpu {r["cpu"]:.0f}% · {r["mbit"]:.2f} Mb/s'
        f' · p99 {r["p99"]:.0f} ms</div></td>'
    )


def main():
    out_path, paths, threads, frames, label, target = parse_args(sys.argv[1:])
    if not out_path or not paths:
        sys.stderr.write(__doc__)
        sys.exit(2)

    data = OrderedDict()
    for p in paths:
        data.update(load(p))

    scenes = [s for s in SCENES if any(k[0] == s for k in data)] or sorted(
        {k[0] for k in data})
    crfs = sorted({k[1] for k in data})
    kbps = sorted({k[2] for k in data})

    def get(sc, c, k):
        return data.get((sc, c, k))

    # worst-scene fps per (crf,kbps) — the config-limiting cell
    worst = {}
    for c in crfs:
        for k in kbps:
            vals = [get(s, c, k) for s in scenes]
            vals = [v for v in vals if v]
            if vals:
                worst[(c, k)] = min(v["fps"] for v in vals)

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
</style></head><body><main>""")

    A("<h1>WUP x264 encoder — Raspberry Pi 4 benchmark</h1>")
    A(('<div class="sub">Pipeline target: <b>capture 1280×720 @ 60 fps → '
       'scale → encode 854×480 @ 59.94 fps</b> I420, GamePad DRH bitstream, '
       '<code>veryfast+zerolatency</code>, CABAC, High profile. '
       'Encoder: <code>wup-x264</code> (videolan @ b35605ace + drh patch). '
       'Cell = sustained encode fps (green ≥ %d target) with CPU%%, '
       'bitrate and p99 latency below.</div>') % int(target))

    # ---- per-scene matrices -------------------------------------------
    A("<h2>Results — fps per scene (rows CRF, cols bitrate)</h2>")
    for s in scenes:
        A(f'<div class="card"><table><thead><tr><th>{s}</th>')
        for k in kbps:
            A(f"<th>{k} kbps</th>")
        A("</tr></thead><tbody>")
        for c in crfs:
            A(f'<tr><td class="scene">CRF {c}</td>')
            for k in kbps:
                A(cell(get(s, c, k), target))
            A("</tr>")
        A("</tbody></table></div>")

    # ---- worst-case pivot ------------------------------------------------
    A("<h2>Worst scene per configuration (the limiting cell)</h2>")
    A('<div class="card"><table><thead><tr><th>CRF \\ kbps</th>')
    for k in kbps:
        A(f"<th>{k}</th>")
    A("</tr></thead><tbody>")
    for c in crfs:
        A(f'<tr><td class="scene">{c}</td>')
        for k in kbps:
            w = worst.get((c, k))
            if w is None:
                A('<td class="pending">—</td>')
            else:
                A(f'<td><div class="fps {cls(w, target)}">'
                  f"{w:.1f}</div></td>")
        A("</tr>")
    A("</tbody></table>")
    A('<div class="note">Each cell is the minimum fps across scenes — '
      "the configuration that limits the pipeline. Aim for ≥ %d everywhere.</div>"
      "</div>" % int(target))

    # ---- metadata / methodology -----------------------------------------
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
      "the frame-thread workers.")
    A("<br><br>Encoder-only numbers: on the live Pi the same SoC also runs "
      "KMS/EGL capture (~10–25 ms/frame), the UDP sender and the attached "
      "thin client's decode. Sustained 60 fps end-to-end requires encoder "
      "headroom plus capture staying under budget.")
    A("</div>")

    A("""<div class="legend">
      <span><b>fps</b> sustained encode throughput</span>
      <span><b>cpu%</b> process CPU during encode</span>
      <span><b>Mb/s</b> output bitrate</span>
      <span><b>p99 ms</b> submit→output latency, 99th percentile</span>
    </div></main></body></html>""")

    with open(out_path, "w") as f:
        f.write("\n".join(parts))
    print(f"wrote {out_path}: {len(data)} cells, "
          f"{len(scenes)} scenes × {len(crfs)} CRF × {len(kbps)} kbps")


if __name__ == "__main__":
    main()
