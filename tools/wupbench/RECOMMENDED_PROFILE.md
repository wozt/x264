# Recommended encoder profile — Raspberry Pi 4

Validated on Pi4 (Cortex-A72) against the full reference matrix
(`results/reference/`, 2592 cells, 2026-11-30):

- **threads = 3** — minimum that holds the 60 fps lock on every tested
  config (t2 dips to 58.4 fps on one config; t4 adds only ~2% margin for
  ~2% more CPU).
- **kbps = 2000–4000** — sweet spot between VBV headroom and CPU cost;
  1000 kbps is cheapest but starves bitrate on complex content.
- **CRF = 12–18** — quality range validated on-device; CRF has little
  effect on encode CPU once bitrate is capped.

At the 60 fps lock the encoder uses ~0.9 core regardless of these
knobs — they trade burst margin and bitrate, not throughput.

Future optimization benchmarks should use this profile only:
`./run_matrix.sh <bin> 200 3` with
`WUPBENCH_CRFS="12 18" WUPBENCH_KBPS="2000 4000"`.

## Encoder parameters (2026-12, decisive.csv)

Head-to-head at the recommended profile (t3, pace60, crf{12,18},
kbps{2000,4000}, heavy scenes noise/video/motion — 24 cells):

| params | cpu_avg range | min fps |
|---|---|---|
| `subme=1` | 80.7–92.7% | 60.3 |
| **`subme=1:aq-mode=0`** | **81.3–84.7%** | **60.2** |

- `subme=1` removes sub-pel motion refinement → kills the #1 hotspot
  (`hpel_filter_neon` ~6.7% + `refine_subpel` ~2.5%). ~+12-17% fps
  unthrottled; at the 60 fps lock it lowers burst CPU.
- `aq-mode=0` disables adaptive quantization → another ~3-8% CPU on
  heavy scenes. Trade-off: uniform QP (no AQ bit redistribution) —
  acceptable for screen content, verify visually on real streams.
- Rejected: forcing `b_have_lowres=0` changes the bitstream
  (`i_inv_qscale_factor` feeds deblock/AQ) — do NOT ship.
- `deblock=-4,-4` gives a small extra gain but weakens the deblocking
  filter; kept at default pending visual validation.

To apply in libwupstream: set `i_subme=1` and `i_aq_mode=0` in the
x264 param table (DRH patch / wupstream.c), gated to the Pi4 profile.

## Build-flag experiments (Pi4, unthrottled t4, video/noise scenes)

| build | fps video | fps noise | cpu | bitstream |
|---|---|---|---|---|
| `-mcpu=cortex-a72 -mtune=cortex-a72` (current) | 156-158 | 140-142 | ~300% | ref |
| + PGO (`-fprofile-use`) | 158.9 | 141.8 | -2-3% | **differs** (FP reassoc. under -ffast-math) |
| + LTO (`-flto=auto`) | 156.4 | 140.4 | identical | differs |

- PGO: ~1% fps / ~2-3% cpu, but changes RD decisions (not bit-identical)
  and needs a 2-stage instrumented build in libwupstream — poor ROI.
- LTO: zero measurable gain — x264 is dominated by hand-written NEON
  asm which LTO cannot improve.
- Remaining C hotspots are orchestration (`macroblock_cache_load` ~4.3%,
  `cache_save` ~2.3%, `slicetype_mb_cost` ~2.6%, `probe_skip` ~1.5%) —
  all feed decisions consumed by ratecontrol; skipping them changes
  the bitstream (verified via WUPBENCH_DEBUG nal_hash).
- `wupstream_frame` RGB->I420 scalar loop only runs on the X11/BGRA
  path; KMS capture already converts on the GPU (yuv_setup shader).
