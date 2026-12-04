#!/usr/bin/env python3
"""Export a reproducible dataset for the BVLOS QUIC thesis.

The curated export (default) contains the CSV/JSON artefacts needed to
recompute every table and figure in Chapter 5 without the raw video.  The
large ``pi/queues.csv`` files are gzip-compressed; ``python/analysis/metrics.py``
reads ``queues.csv.gz`` transparently.

Usage:
    python3 scripts/export_dataset.py
    python3 scripts/export_dataset.py --full      # includes raw video/logs

The output is written to ``dataset/``.  It is deterministic: files are sorted,
gzip headers carry no timestamp, and ``checksums.sha256`` covers every file.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
RESULTS = ROOT / "results"
CONFIG = ROOT / "config"
OUT = ROOT / "dataset"

BLOCKS = ["b1", "b2", "b3", "b4", "b5"]
CONFIGS = ["B0", "B1a", "B1b", "B2"]
SCENARIOS = ["M1", "M2"]
MAIN_RUNS = [f"{b}-{c}-{s}" for b in BLOCKS for c in CONFIGS for s in SCENARIOS]
STABILITY_RUNS = ["stability-B2-M1"]

COMMON_FILES = [
    "manifest.json",
    "t0.json",
    "gcs_summary.json",
    "gcs_conn.csv",
    "probes.csv",
    "telemetry.csv",
    "decoded.csv",
    "adapter_cmd.csv",
    "adapter_tel.csv",
    "adapter_anomalies.csv",
    "rate_pc.csv",
    "resources_pc.csv",
    "tc_stats.csv",
    "capacity_events.csv",
    "tc_manifest.txt",
    "sitl_ready.json",
]
PI_FILES = [
    "rate.csv",
    "resources.csv",
    "companion_summary.json",
    "encoder_frames.csv",
    "encoder_control.csv",
    "cmd_fwd.csv",
]
GZIP_FILES = ["pi/queues.csv"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def gzip_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as fh:
        data = fh.read()
    with dst.open("wb") as fh:
        with gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:
            gz.write(data)


def copy_full_run(run_id: str, dst: Path) -> None:
    src = RUNS / run_id
    skip = {"sitl"}
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(src)
        if rel.parts and rel.parts[0] in skip:
            continue
        copy_file(path, dst / rel)


def export_run(run_id: str, full: bool) -> dict:
    src = RUNS / run_id
    dst = OUT / "runs" / run_id
    if full:
        copy_full_run(run_id, dst)
    else:
        for name in COMMON_FILES:
            p = src / name
            if p.exists():
                copy_file(p, dst / name)
        for name in PI_FILES:
            p = src / "pi" / name
            if p.exists():
                copy_file(p, dst / "pi" / name)
        for name in GZIP_FILES:
            p = src / name
            if p.exists():
                gzip_file(p, dst / (name + ".gz"))
    manifest_path = src / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    return {
        "run_id": run_id,
        "block": run_id.split("-")[0],
        "config": manifest.get("config", run_id.split("-")[-2]),
        "scenario": manifest.get("scenario", run_id.split("-")[-1]),
        "mode": manifest.get("mode", ""),
        "seed": manifest.get("experiment", {}).get("experiment", {}).get("seed", ""),
        "wall_start": manifest.get("wall_start", ""),
        "wall_end": manifest.get("wall_end", ""),
        "exit_codes": json.dumps(manifest.get("exit_codes", {}), sort_keys=True),
    }


def write_manifest(rows: list[dict]) -> None:
    fields = [
        "run_id",
        "block",
        "config",
        "scenario",
        "mode",
        "seed",
        "wall_start",
        "wall_end",
        "exit_codes",
    ]
    with (OUT / "MANIFEST.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def write_file_index() -> None:
    rows = []
    for path in sorted(OUT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(OUT)
        if rel.name in {"FILES.csv", "checksums.sha256"}:
            continue
        rows.append({"path": rel.as_posix(), "bytes": path.stat().st_size, "sha256": sha256(path)})
    with (OUT / "FILES.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["path", "bytes", "sha256"])
        w.writeheader()
        w.writerows(rows)
    with (OUT / "checksums.sha256").open("w") as fh:
        for row in rows:
            fh.write(f"{row['sha256']}  {row['path']}\n")


def write_readme(full: bool) -> None:
    mode = "lengkap" if full else "terkurasi"
    text = f"""# Dataset eksperimen BVLOS QUIC ({mode})

Repositori: <https://github.com/walidtoni/quic-bvlos-research>
Tag konfigurasi: `freeze-1`; tag arsip dataset: `dataset-freeze-1`

Dataset ini berisi artefak eksperimen untuk skripsi
*Perancangan dan Evaluasi Arsitektur Komunikasi Terpadu untuk Trafik Kendali,
Telemetri, dan Video pada UAV BVLOS* (Walid Syaadan Sulthoni, Elektronika dan
Instrumentasi, FMIPA UGM, 2026).

## Isi

- `runs/` — 40 \u201crun\u201d utama (5 blok \u00d7 4 konfigurasi \u00d7 2 skenario) dan
  satu uji stabilitas 30 menit pada B2--M1.
- `results/` — keluaran beku `python3 -m analysis.analyze`: `per_run.csv`,
  `summary.md`, `summary.json`, matriks indikator, dan gambar Bab 5.
- `config/` — konfigurasi eksperimen, daftar ID probe, dan parameter SITL yang
  dibekukan sebelum pengambilan data.
- `MANIFEST.csv` — metadata per run (blok, konfigurasi, skenario, seed,
  waktu mulai/selesai, kode keluar).
- `FILES.csv` dan `checksums.sha256` — ukuran dan SHA-256 setiap berkas.

Berkas `pi/queues.csv` disimpan sebagai `pi/queues.csv.gz` agar ukuran dataset
tetap wajar. `python/analysis/metrics.py` membaca keduanya secara transparan;
untuk alat lain gunakan `gunzip`.

## Reproduksi

```bash
cd python
python3 -m analysis.analyze ../dataset/runs --out /tmp/bvlos-repro
diff ../dataset/results/per_run.csv /tmp/bvlos-repro/per_run.csv
```

Perintah di atas menghasilkan ulang tabel dan gambar dari data mentah tanpa
memerlukan video. Dataset terkurasi ini telah diverifikasi menghasilkan
`per_run.csv` yang identik dengan `results/per_run.csv` (selisih maksimum 0,0).
Untuk merekonstruksi video, lihat `python/render_received.py`; berkas
`received.h264` dan `received_index.csv` tidak disertakan pada ekspor terkurasi.

## Ekspor ulang

```bash
python3 scripts/export_dataset.py          # terkurasi (~45 MB)
python3 scripts/export_dataset.py --full   # lengkap, termasuk video (~2 GB)
```

Opsi `--full` membutuhkan direktori `runs/` mentah dan tidak dimaksudkan untuk
di-commit ke Git.

## Lisensi

Kode: MIT (lihat `../LICENSE`). Data eksperimen: CC BY 4.0 (lihat
`../LICENSE-DATA`). Klip UAV-OBB digunakan sesuai lisensi CC BY 4.0 dari
penyedia aslinya.
"""
    (OUT / "README.md").write_text(text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="include raw video, logs, and SITL files")
    args = parser.parse_args()

    if not RUNS.is_dir():
        print(f"error: {RUNS} tidak ditemukan", file=sys.stderr)
        return 1

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    rows = []
    for run_id in MAIN_RUNS + STABILITY_RUNS:
        if not (RUNS / run_id).is_dir():
            print(f"warning: {run_id} tidak ditemukan, dilewati", file=sys.stderr)
            continue
        rows.append(export_run(run_id, args.full))

    if RESULTS.is_dir():
        shutil.copytree(RESULTS, OUT / "results")
    if CONFIG.is_dir():
        shutil.copytree(CONFIG, OUT / "config")

    write_manifest(rows)
    write_readme(args.full)
    write_file_index()

    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"dataset: {OUT} ({total / 1048576:.1f} MB, {len(rows)} run)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
