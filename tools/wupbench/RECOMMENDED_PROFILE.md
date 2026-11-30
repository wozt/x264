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
