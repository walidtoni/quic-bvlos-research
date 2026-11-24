#!/usr/bin/env bash
# Menyiapkan klip sumber tetap (Batasan 1.3 butir 7, Subbab 3.2.3) dari rekaman udara apa pun:
# potong ke durasi tetap, 1280×720, 30 fps CFR, tanpa audio, H.264 berkualitas tinggi (CRF 16)
# agar artefak klip sumber tidak mendominasi pengodean ulang di Pi. Menulis data/clip.json
# (sumber, lisensi, SHA-256, hasil ffprobe) untuk dicantumkan di manifest dan Bab 3. Metadata global
# masukan (lokasi GPS, perangkat, waktu rekam) dibuang dari clip.mp4.
#
#   data/prepare_clip.sh <masukan> <mulai_s> <durasi_s> "<URL sumber>" "<lisensi>"
#   mis.: data/prepare_clip.sh ~/Downloads/drone.mp4 5 90 "https://…" "Pexels License"
#
# PINGPONG=1: rekaman pendek disusun maju–mundur–maju (durasi akhir ≈ 3 × durasi_s) tanpa potongan
# adegan; frame titik balik tidak diulang. Segmen diskalakan ke 720p SEBELUM dibalik (filter reverse
# menyimpan seluruh segmen di RAM: ±1,6 GB untuk 38 s).
#   mis.: PINGPONG=1 data/prepare_clip.sh traffic.mp4 0 38 "https://…" "CC BY 4.0"
set -euo pipefail
cd "$(dirname "$0")"
IN=${1:?berkas masukan}; SS=${2:-0}; DUR=${3:-90}; SRC=${4:?URL/asal klip}; LIC=${5:?lisensi}
PINGPONG=${PINGPONG:-0}
TOTAL=$(python3 -c "import sys; print(float(sys.argv[1]) * (3 if sys.argv[2] == '1' else 1))" "$DUR" "$PINGPONG")
python3 -c "import sys; t=float(sys.argv[1]); sys.exit(0 if 60 <= t <= 120 else 1)" "$TOTAL" \
  || { echo "durasi akhir $TOTAL s harus 60–120 s"; exit 1; }
NORM="scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=30,format=yuv420p"
if [ "$PINGPONG" = 1 ]; then
  # maju | mundur tanpa frame pertama | maju tanpa frame pertama → tidak ada frame ganda di titik balik
  FC="[0:v]${NORM},split=3[f][r][g];[r]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rv];"
  FC+="[g]trim=start_frame=1,setpts=PTS-STARTPTS[g2];[f][rv][g2]concat=n=3:v=1:a=0[out]"
  ffmpeg -hide_banner -loglevel error -y -ss "$SS" -t "$DUR" -i "$IN" -an -map_metadata -1 -map_chapters -1 -filter_complex "$FC" -map "[out]" \
    -c:v libx264 -preset slow -crf 16 -g 30 -bf 0 -movflags +faststart clip.mp4
else
  ffmpeg -hide_banner -loglevel error -y -ss "$SS" -t "$DUR" -i "$IN" -an -map_metadata -1 -map_chapters -1 -vf "$NORM" \
    -c:v libx264 -preset slow -crf 16 -g 30 -bf 0 -movflags +faststart clip.mp4
fi
SHA=$(sha256sum clip.mp4 | cut -d' ' -f1)
PROBE=$(ffprobe -v error -select_streams v:0 -count_frames \
  -show_entries stream=width,height,r_frame_rate,nb_read_frames,bit_rate:format=duration -of json clip.mp4)
python3 - "$SRC" "$LIC" "$SHA" "$IN" "$SS" "$DUR" "$PROBE" "$PINGPONG" <<'EOF'
import json, sys
src, lic, sha, inp, ss, dur, probe, pp = sys.argv[1:]
p = json.loads(probe)
m = {"source": src, "license": lic, "sha256": sha, "original_file": inp, "trim_start_s": float(ss),
     "segment_s": float(dur), "construction": "maju-mundur-maju (ping-pong)" if pp == "1" else "potongan tunggal",
     "ffprobe": p}
json.dump(m, open("clip.json", "w"), indent=1)
s = p["streams"][0]
print(f"clip.mp4: {s['width']}x{s['height']} @ {s['r_frame_rate']}, {s['nb_read_frames']} frame, "
      f"{float(p['format']['duration']):.1f} s, {int(s.get('bit_rate', 0))/1e6:.1f} Mbit/s")
print(f"SHA-256 {sha} → data/clip.json")
EOF
