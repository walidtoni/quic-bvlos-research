#!/usr/bin/env bash
# Pilot (bukan data utama): bandingkan aturan naik mekanisme A — "all" (Pers. 3.3 proposal)
# vs "median" — pada B1b dan B2 skenario M2 di clab. Urutan ABBA per ulangan agar drift sesi
# tidak berpihak. Run yang sudah punya manifest dilewati (aman dihentikan dan dilanjutkan).
# Hasil: runs_clab_inc/{a,m}<rep>-<cfg>-M2; ringkasan: python3 python/compare_inc_rule.py
set -euo pipefail
cd "$(dirname "$0")/.."
REPS=${REPS:-3}
for rep in $(seq 1 "$REPS"); do
  if (( rep % 2 )); then order="B1b:all B1b:median B2:median B2:all"
  else order="B1b:median B1b:all B2:all B2:median"; fi
  for item in $order; do
    cfg=${item%%:*}; rule=${item##*:}
    id="${rule:0:1}${rep}-${cfg}-M2"
    d="runs_clab_inc/$id"
    if [[ -f $d/manifest.json && ! -f $d/INTERRUPTED ]]; then echo "lewati $id"; continue; fi
    echo "### $id ($rule)"
    python3 python/orchestrator.py --config "config/experiment_clab_inc_$rule.toml" one "$id"
  done
done
