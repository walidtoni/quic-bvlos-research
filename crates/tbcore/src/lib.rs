//! tbcore — inti perangkat lunak testbed komunikasi terpadu UAV BVLOS.
//!
//! Modul ini dipakai bersama oleh `companion` (Raspberry Pi 4) dan `gcs` (PC).
//! Seluruh modul hanya memakai pustaka standar Rust sehingga dapat diuji unit
//! (`cargo test -p tbcore`) tanpa QUIC, jaringan, atau perangkat keras.
//!
//! Pemetaan ke proposal (revisi-1):
//! - [`sched`]  : mekanisme P (Subbab 3.3.1) dan kebijakan dasar identik
//!                (telemetri latest-only, kedaluwarsa frame 300 ms).
//! - [`rate`]   : mekanisme A (Subbab 3.3.2, Persamaan 3.1–3.3).
//! - [`frag`]   : fragmentasi dan perakitan frame video (Subbab 3.2.3).
//! - [`wire`]   : envelope aplikasi dan korelasi transaksi (Subbab 3.2.2).
//! - [`mavlink`]: pengemasan/penguraian MAVLink 2 minimal.
//! - [`clock`]  : CLOCK_MONOTONIC (Subbab 3.5, sinkronisasi waktu).
//! - [`config`] : konfigurasi B0/B1a/B1b/B2.

pub mod clock;
pub mod config;
pub mod csvlog;
pub mod frag;
pub mod mavlink;
pub mod rate;
pub mod sched;
pub mod sys;
pub mod wire;
