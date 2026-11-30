#!/bin/sh
# run_matrix.sh — run the WUP encoder benchmark matrix and emit CSV.
#
# Usage:
#   ./run_matrix.sh <wupbench-binary> [frames] [threads]
#
# Environment:
#   WUPBENCH_LOADDIR  directory containing scene-<name>.raw dumps
#                    (created with WUPBENCH_DUMP). If unset, scenes are
#                    generated procedurally (slower, pollutes perf).
#   WUPBENCH_BUILD    build label written to the CSV  (default "build")
#   WUPBENCH_PACE     real-time fps lock: 0=unthrottled, 30, 60…
#                    (default 0)
#   WUPBENCH_SCENES   space-separated scene list (default: all six)
#   WUPBENCH_CRFS     space-separated CRF list
#                    (default: "12 18" — see RECOMMENDED_PROFILE.md)
#   WUPBENCH_KBPS     space-separated kbps list
#                    (default: "2000 4000" — see RECOMMENDED_PROFILE.md)
#
# Output CSV columns:
#   build,scene,crf,kbps,pace,threads,frames,fps,p99_ms,cpu_pct,mbit_s
# One header line, then one row per run. Append-friendly.

set -eu

BIN=${1:?usage: run_matrix.sh <wupbench> [frames] [threads]}
FRAMES=${2:-200}
THREADS=${3:-4}

BUILD=${WUPBENCH_BUILD:-build}
PACE=${WUPBENCH_PACE:-0}

SCENES=${WUPBENCH_SCENES:-"still desktop scroll motion noise video"}
CRFS=${WUPBENCH_CRFS:-"12 18"}
KBPS=${WUPBENCH_KBPS:-"2000 4000"}

echo "build,scene,crf,kbps,pace,threads,frames,fps,p99_ms,cpu_pct,mbit_s"

for s in $SCENES; do
  for c in $CRFS; do
    for k in $KBPS; do
      if [ -n "${WUPBENCH_LOADDIR:-}" ]; then
        out=$(WUPBENCH_LOAD="$WUPBENCH_LOADDIR/scene-$s.raw" \
              "$BIN" "$s" "$FRAMES" "$THREADS" "$c" "$k" "" "$PACE" 2>/dev/null)
      else
        out=$("$BIN" "$s" "$FRAMES" "$THREADS" "$c" "$k" "" "$PACE" 2>/dev/null)
      fi
      # wupbench line:
      #   video   n= 203  fps=169.5  enc_ms avg= 0.02 p50= 0.02 p95= 0.03
      #   p99= 0.04 max=  0.04    5.20 Mbit/s  cpu= 275%
      echo "$out" | awk -v b="$BUILD" -v scene="$s" -v crf="$c" \
                    -v kbps="$k" -v pace="$PACE" -v th="$THREADS" '
        {
          n=""; fps=""; p99=""; mbit=""; cpu=""
          for (i = 1; i <= NF; i++) {
            if ($i == "n=")         n=$(i+1)
            else if ($i == "fps=")  fps=$(i+1)
            else if ($i ~ /^fps=/)   fps=substr($i,5)
            else if ($i == "p99=")   p99=$(i+1)
            else if ($i ~ /Mbit\/s/) mbit=$(i-1)
            else if ($i == "cpu=")   cpu=$(i+1)
          }
          gsub(/%/,"",cpu)
          # p99 is printed in seconds by wupbench -> convert to ms
          printf "%s,%s,%s,%s,%s,%s,%s,%.2f,%.1f,%s,%.2f\n",
                 b,scene,crf,kbps,pace,th,n,fps,p99*1000,cpu,mbit
        }'
    done
  done
done
