# Dataset eksperimen BVLOS QUIC (terkurasi)

Repositori: <https://github.com/walidtoni/quic-bvlos-research>
Tag konfigurasi: `freeze-1`; tag arsip dataset: `dataset-freeze-1`

Dataset ini berisi artefak eksperimen untuk skripsi
*Perancangan dan Evaluasi Arsitektur Komunikasi Terpadu untuk Trafik Kendali,
Telemetri, dan Video pada UAV BVLOS* (Walid Syaadan Sulthoni, Elektronika dan
Instrumentasi, FMIPA UGM, 2026).

## Isi

- `runs/` — 40 “run” utama (5 blok × 4 konfigurasi × 2 skenario) dan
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
