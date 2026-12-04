# bvlos-testbed

Kode penelitian skripsi **"Perancangan dan Evaluasi Arsitektur Komunikasi Terpadu untuk
Trafik Kendali, Telemetri, dan Video pada UAV BVLOS"** (Walid Syaadan Sulthoni, Elins
FMIPA UGM). Mewujudkan metodologi Bab 3 proposal revisi-1: empat konfigurasi
B0/B1a/B1b/B2 × dua skenario M1/M2, 40 run HWIL Raspberry Pi 5, satu uji stabilitas 30 menit.

Dokumentasi teknis lengkap (arsitektur, protokol, kalibrasi, skema data, rumus analisis,
checklist) ada di dokumen pendamping "Dokumentasi Teknis Testbed UAV BVLOS QUIC".
Panduan langkah demi langkah (PC, Raspberry Pi, kalibrasi, pengambilan data): `../../../RUN-GUIDE.md`
(di root `main/`).

Alat bantu: `python/check_setup.py` (pemeriksaan kesiapan, tidak mengubah apa pun),
`python/progress.py` (sisa waktu run), `python/live_view.py` (peta MAVProxy + video yang diterima,
opsional, terminal terpisah tanpa sudo).

## Mode eksekusi

| Mode | Konfigurasi | Emulator | SITL | Companion/encoder | Root | Untuk |
|---|---|---|---|---|---|---|
| `hwil` | `config/experiment.toml` | `tc` di namespace (`emu/netns_setup.sh`) | ArduPlane 4.4.0 | Raspberry Pi 5 (SSH) | ya | **data utama** |
| `clab` | `config/experiment_clab.toml` | `tc` di Containerlab (`emu/clab.py`), susunan identik | ArduPlane 4.4.0 | container `uav` (x86) | tidak | validasi pipa lab sebelum Pi |
| `local` | `config/experiment_dev_sitl.toml` | `emu/udp_emu.py` | ArduPlane 4.4.0 | proses PC, x264 | tidak | pengembangan sitl/adapter/video |
| `local` | `config/experiment_local.toml` | `emu/udp_emu.py` | `sitl_stub.py` | proses PC, video sintetis | tidak | uji asap cepat |

Hanya `hwil` menghasilkan data penelitian. ArduPlane SITL yang dibekukan adalah
`project/tools/ardupilot-sitl` (ArduPlane V4.4.0, 710b94a8), dirujuk relatif oleh `[sitl].ardupilot_dir`.

## Validasi tanpa Pi — mode clab (tanpa root)

```bash
docker build -t bvlos-node:24.04 emu/clab      # sekali (basis skripsi-node:24.04 dari project/emulator/clab)
python3 emu/clab.py up                          # uav — edge — core — gcs, qdisc = netns_setup.sh
EMU=clab calib/calib_tc.sh && python3 calib/summarize_tc.py calib/out_tc_clab
python3 calib/calib_rttref.py --config config/experiment_clab.toml --write
python3 python/orchestrator.py --config config/experiment_clab.toml pilot
python3 python/orchestrator.py --config config/experiment_clab.toml plan     # 40 run, 5 blok acak
python3 python/orchestrator.py --config config/experiment_clab.toml block    # satu blok (8 run, ± 35 menit); ulangi kapan saja
python3 python/orchestrator.py --config config/experiment_clab.toml status   # sah / gagal prosedur / belum + sisa waktu
cd python && python3 -m analysis.analyze ../runs_clab --out ../results_clab
python3 emu/clab.py down
```

SITL nyata saja (mis. untuk `verify_probe_ids.py`): `python3 python/orchestrator.py sitl` — SITL
disiapkan seperti pada run (misi, ARMING_CHECK=0, arm, AUTO, melewati E = 2 km) lalu tetap terbang.

## Mulai cepat — mode lokal (tanpa Pi, tanpa root; HANYA pengembangan)

```bash
./certs/gen_certs.sh
cargo build --release -p gcs -p companion
python3 python/sitl_stub.py --port 5763 &                       # SITL tiruan untuk verifikasi ID
python3 python/verify_probe_ids.py --connect tcp:127.0.0.1:5763 --need 300 \
    --out config/probe_ids_local.txt --report calib/probe_ids_report_stub.csv
kill %1
python3 calib/calib_rttref.py --config config/experiment_local.toml --write
python3 python/orchestrator.py --config config/experiment_local.toml plan
python3 python/orchestrator.py --config config/experiment_local.toml run
cd python && python3 -m analysis.analyze ../runs_local --out ../results_local
```

## Data utama — mode HWIL (lab)

```bash
./scripts/setup_pc.sh;  scp scripts/setup_pi.sh pi@10.10.0.2: && ssh pi@10.10.0.2 ./setup_pi.sh
./certs/gen_certs.sh && ./scripts/build_on_pi.sh && ./scripts/deploy_pi.sh   # build_pi.sh = kompilasi silang (risiko glibc)
sudo emu/netns_setup.sh enp1s0
sudo -E ~/venv-ardupilot/bin/python3 python/check_setup.py
# kalibrasi Tabel 3.4
sudo calib/calib_tc.sh && python3 calib/summarize_tc.py
python3 python/orchestrator.py sitl &   # SITL nyata yang dibekukan, terbang AUTO
python3 python/verify_probe_ids.py --connect tcp:127.0.0.1:5763 --need 300  --out config/probe_ids.txt --report calib/probe_ids_report.csv
python3 python/verify_probe_ids.py --connect tcp:127.0.0.1:5763 --need 1800 --out config/probe_ids_stability.txt --report calib/probe_ids_stab_report.csv
calib/tls_negative_test.sh && python3 calib/calib_clock.py
sudo -E ~/venv-ardupilot/bin/python3 calib/calib_rttref.py --config config/experiment.toml --write
# pilot → bekukan → data utama (selalu python venv: sudo memakai PATH sistem)
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py pilot
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py plan
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py block    # per blok; atau `run` untuk semua sisa
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py stability
cd python && python3 -m analysis.analyze ../runs --out ../results
```

## Dataset

Repositori ini juga menjadi arsip dataset penelitian pada tag
`dataset-freeze-1` (konfigurasi beku: `freeze-1`):
<https://github.com/walidtoni/quic-bvlos-research>. Dataset terkurasi
(±45 MB) berisi 40 run utama, satu uji stabilitas, `results/` beku, dan
konfigurasi. Berkas besar seperti `received.h264`, log, dan `sitl/` tidak
disertakan; `pi/queues.csv` disimpan sebagai `.gz`.

```bash
python3 scripts/export_dataset.py          # tulis dataset/ terkurasi
python3 scripts/export_dataset.py --full   # arsip lengkap (~2 GB, lokal)
cd python && python3 -m analysis.analyze ../dataset/runs --out /tmp/repro
```

Rincian isi, checksum, dan cara reproduksi ada di `dataset/README.md`.
Lisensi kode: MIT (`LICENSE`). Lisensi data: CC BY 4.0 (`LICENSE-DATA`).

## Struktur

| Lokasi | Isi |
|---|---|
| `crates/tbcore` | mekanisme P (`sched.rs`), mekanisme A (`rate.rs`), fragmentasi, envelope, MAVLink minimal — 28 uji unit |
| `crates/companion`, `crates/gcs` | aplikasi Pi dan server GCS (Rust, quiche 0.26.1) |
| `python/` | adapter, encoder/decoder GStreamer, monitor, orkestrator, analisis |
| `emu/` | topologi namespace + `tc` (data utama), `clab.py` (tc di Containerlab, validasi), `udp_emu.py` (pengembangan) |
| `calib/` | kalibrasi Tabel 3.4 |
| `config/` | konfigurasi beku, misi, parameter SITL, daftar ID probe |

## Uji

```bash
cargo test -p tbcore
cd python && python3 tests/run_all.py      # atau: python3 -m pytest tests
```

Lisensi kode: MIT; lisensi data: CC BY 4.0. `config/probe_ids_local.txt` berasal dari `sitl_stub.py` dan **tidak boleh** dipakai pada SITL nyata.
