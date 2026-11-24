//! gcs — server Ground Control Station pada PC (namespace `gcs`).
//!
//! * Menerima satu koneksi QUIC dari companion (TLS 1.3, sertifikat server).
//! * Menetapkan t = 0 = saat koneksi terbentuk + warm-up 10 s (ditulis ke t0.json
//!   agar `tc_scheduler.py` mengubah kapasitas tepat pada t = 10 s dan 40 s).
//! * Melepas probe COMMAND_LONG terjadwal 5 Hz (300 transaksi), mencatat RTT
//!   transaksi dengan CLOCK_MONOTONIC PC (Persamaan 3.4).
//! * Mencatat telemetri (untuk AoI, Persamaan 3.7), merakit frame video dan
//!   meneruskannya ke `decoder.py`.
//! Keluaran: probes.csv, telemetry.csv, video_rx.csv, gcs_conn.csv, t0.json, gcs_summary.json
//!
//! Contoh:
//!   ip netns exec gcs gcs --listen 10.20.0.2:4433 --cert certs/gcs.pem --key certs/gcs.key \
//!     --probe-ids config/probe_ids.txt --run-id blk1-B2-M2 --out runs/blk1-B2-M2 \
//!     --dec-sock /run/tb/dec.sock

#[path = "../../quic_common.rs"]
mod quic_common;

use quic_common::*;
use std::io::Write;
use std::net::{SocketAddr, UdpSocket};
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::time::{Duration, Instant};
use tbcore::clock::mono_ns;
use tbcore::csvlog::Csv;
use tbcore::frag::{Event, Reassembler};
use tbcore::mavlink::{self, MAV_RESULT_UNSUPPORTED};
use tbcore::sys::{json_str, poll_readable, urandom, Args};
use tbcore::wire::{run_hash, Dgram, Record, RecordReader};
use tbcore::row;

const STREAM_ID: u64 = 0;

struct Probe {
    txid: u64,
    command_id: u16,
    t_sched: u64,
    t_release: Option<u64>,
    t_ack: Option<u64>,
    adapter_ns: Option<u64>,
    result: Option<u8>,
    ack_command: Option<u16>,
    ndup: u32,
}

fn load_ids(path: &str, n: usize) -> Vec<u16> {
    let s = std::fs::read_to_string(path).unwrap_or_else(|e| panic!("baca {path}: {e}"));
    let ids: Vec<u16> = s
        .lines()
        .map(|l| l.split('#').next().unwrap().trim())
        .filter(|l| !l.is_empty())
        .map(|l| l.parse().expect("ID probe harus u16"))
        .collect();
    let mut uniq = ids.clone();
    uniq.sort();
    uniq.dedup();
    assert_eq!(uniq.len(), ids.len(), "daftar ID probe memuat duplikat");
    assert!(ids.len() >= n, "ID probe terverifikasi hanya {} < {} (Subbab 3.2.2: data utama belum boleh dimulai)", ids.len(), n);
    ids[..n].to_vec()
}

fn main() {
    let a = Args::from_env();
    let run_id = a.req("run-id");
    let out_dir = PathBuf::from(a.req("out"));
    std::fs::create_dir_all(&out_dir).unwrap();
    let listen: SocketAddr = a.req("listen").parse().unwrap();
    let probe_hz = a.f64_or("probe-hz", 5.0);
    let warmup_s = a.f64_or("warmup-s", 10.0);
    let measure_s = a.f64_or("measure-s", 60.0);
    let drain_s = a.f64_or("drain-s", 2.0);
    let deadline_ns = (a.f64_or("deadline-ms", 2000.0) * 1e6) as u64;
    let n_probes = a.u64_or("n-probes", (probe_hz * measure_s).round() as u64) as usize;
    let ids = load_ids(&a.req("probe-ids"), n_probes);
    let sysid = a.u64_or("sysid", 255) as u8;
    let compid = a.u64_or("compid", 190) as u8;
    let tgt_sys = a.u64_or("target-sys", 1) as u8;
    let tgt_comp = a.u64_or("target-comp", 1) as u8;
    let wait_conn = Duration::from_secs(a.u64_or("wait-conn-s", 90));
    let rh = run_hash(&run_id);

    let sock = UdpSocket::bind(listen).unwrap();
    sock.set_nonblocking(true).unwrap();
    let mut cfg = base_config(64);
    cfg.load_cert_chain_from_pem_file(&a.req("cert")).expect("sertifikat server");
    cfg.load_priv_key_from_pem_file(&a.req("key")).expect("kunci server");
    cfg.verify_peer(false); // otorisasi client tidak dievaluasi (Batasan 1.3)

    let mut probes_csv = Csv::create(&out_dir.join("probes.csv"), &[
        "idx", "txid", "command_id", "t_sched_ns", "t_release_ns", "t_ack_ns", "adapter_ns", "rtt_ms",
        "result", "ack_command", "n_dup", "status",
    ]).unwrap();
    let mut tel_csv = Csv::create(&out_dir.join("telemetry.csv"), &["sample_no", "ingress_ns", "rx_ns", "flag"]).unwrap();
    let mut vid_csv = Csv::create(&out_dir.join("video_rx.csv"), &[
        "frame_id", "key", "status", "got", "cnt", "first_rx_ns", "event_ns", "bytes",
    ]).unwrap();
    let mut conn_csv = Csv::create(&out_dir.join("gcs_conn.csv"), &[
        "t_ns", "rtt_ms", "cwnd", "recv_bytes", "sent_bytes", "lost", "dgram_recv",
    ]).unwrap();
    let mut anomalies: Vec<String> = Vec::new();

    let mut dec: Option<UnixStream> = None;
    let mut dec_buf: Vec<u8> = Vec::new();
    let mut dec_dropped = 0u64;
    if let Some(p) = a.get("dec-sock") {
        match UnixStream::connect(p) {
            Ok(s) => {
                s.set_nonblocking(true).unwrap();
                dec = Some(s);
            }
            Err(e) => anomalies.push(format!("decoder tidak tersambung: {e}")),
        }
    }

    let mut buf = vec![0u8; 65535];
    let mut out = vec![0u8; MAX_UDP_PAYLOAD];
    let mut sbuf = vec![0u8; 65535];
    let mut pacer = Pacer::default();
    let mut conn: Option<quiche::Connection> = None;
    let mut reader = RecordReader::default();
    let mut stream_pending: Vec<u8> = Vec::new();
    let mut reasm = Reassembler::new(300_000_000, 256);
    let mut probes: Vec<Probe> = Vec::with_capacity(n_probes);
    let mut next_probe = 0usize;
    let mut t0: Option<u64> = None;
    let mut hb_next = 0u64;
    let mut seq: u8 = 0;
    let mut last_sample: Option<(u32, u64)> = None;
    let mut next_stat = 0u64;
    let mut hello: Option<(u64, u8)> = None;
    let mut quic_deadline: Option<Instant> = None;
    let started = Instant::now();
    let period = (1e9 / probe_hz) as u64;

    loop {
        quic_deadline = quic_deadline.or_else(|| conn.as_ref().and_then(|c| c.timeout()).map(|d| Instant::now() + d));
        let next_probe_at = t0.and_then(|t| (next_probe < n_probes).then(|| {
            let due = t + next_probe as u64 * period;
            Instant::now() + Duration::from_nanos(due.saturating_sub(mono_ns()))
        }));
        let wait = wait_ms(&[quic_deadline, pacer.next_release(), next_probe_at], 2);
        let ready = poll_readable(&[sock.as_raw_fd()], wait);

        // ---------------------------------------------- terima paket
        if ready[0] {
            loop {
                let (len, from) = match sock.recv_from(&mut buf) {
                    Ok(v) => v,
                    Err(_) => break,
                };
                if conn.is_none() {
                    let hdr = match quiche::Header::from_slice(&mut buf[..len], quiche::MAX_CONN_ID_LEN) {
                        Ok(h) => h,
                        Err(_) => continue,
                    };
                    if hdr.ty != quiche::Type::Initial {
                        continue;
                    }
                    if !quiche::version_is_supported(hdr.version) {
                        let n = quiche::negotiate_version(&hdr.scid, &hdr.dcid, &mut out).unwrap();
                        let _ = sock.send_to(&out[..n], from);
                        continue;
                    }
                    let scid_b = urandom(quiche::MAX_CONN_ID_LEN);
                    let scid = quiche::ConnectionId::from_vec(scid_b);
                    conn = Some(quiche::accept(&scid, None, listen, from, &mut cfg).unwrap());
                }
                let c = conn.as_mut().unwrap();
                let _ = c.recv(&mut buf[..len], quiche::RecvInfo { from, to: listen });
            }
            quic_deadline = None;
        }
        let Some(c) = conn.as_mut() else {
            if started.elapsed() > wait_conn {
                eprintln!("tidak ada koneksi companion dalam {wait_conn:?}");
                std::process::exit(3);
            }
            continue;
        };
        if let Some(d) = quic_deadline {
            if Instant::now() >= d {
                c.on_timeout();
            }
        }
        let now = mono_ns();

        // ---------------------------------------------- t0 setelah koneksi terbentuk
        if c.is_established() && t0.is_none() {
            let est_ns = now;
            let t = now + (warmup_s * 1e9) as u64;
            t0 = Some(t);
            hb_next = now;
            for (i, id) in ids.iter().enumerate() {
                probes.push(Probe {
                    txid: ((rh & 0x0000_FFFF_FFFF_FFFF) << 16) | i as u64,
                    command_id: *id,
                    t_sched: t + i as u64 * period,
                    t_release: None, t_ack: None, adapter_ns: None, result: None, ack_command: None, ndup: 0,
                });
            }
            let j = format!(
                "{{\"run_id\":{},\"established_ns\":{},\"t0_ns\":{},\"warmup_s\":{},\"measure_s\":{},\"drain_s\":{},\"probe_hz\":{},\"n_probes\":{}}}",
                json_str(&run_id), est_ns, t, warmup_s, measure_s, drain_s, probe_hz, n_probes
            );
            // tulis atomik: tc_scheduler menunggu berkas ini
            let tmp = out_dir.join("t0.json.tmp");
            std::fs::write(&tmp, j).unwrap();
            std::fs::rename(&tmp, out_dir.join("t0.json")).unwrap();
        }

        // ---------------------------------------------- stream masuk (Hello, ACK)
        let readable: Vec<u64> = c.readable().collect();
        for s in readable {
            while let Ok((n, _)) = c.stream_recv(s, &mut sbuf) {
                if s == STREAM_ID {
                    reader.push(&sbuf[..n]);
                }
            }
        }
        while let Some(rec) = reader.next() {
            match rec {
                Some(Record::Hello { run_hash, treatment }) => {
                    if run_hash != rh {
                        anomalies.push("run_hash companion berbeda dengan GCS".into());
                    }
                    hello = Some((run_hash, treatment));
                }
                Some(Record::Ack { txid, command_id, result, adapter_ns, mav }) => {
                    let idx = (txid & 0xFFFF) as usize;
                    let ok_run = (txid >> 16) == (rh & 0x0000_FFFF_FFFF_FFFF);
                    // Periksa endpoint dari frame MAVLink asli (sysid/target).
                    let ep_ok = mavlink::parse_v2(&mav)
                        .and_then(|f| mavlink::decode_command_ack(&f).map(|a| (f.sysid, a)))
                        .map(|(sys, ack)| sys == tgt_sys && (ack.target_system == 0 || ack.target_system == sysid))
                        .unwrap_or(false);
                    match probes.get_mut(idx) {
                        Some(p) if ok_run && p.txid == txid && ep_ok => {
                            if p.t_ack.is_some() {
                                p.ndup += 1;
                            } else {
                                p.t_ack = Some(now);
                                p.adapter_ns = Some(adapter_ns);
                                p.result = Some(result);
                                p.ack_command = Some(command_id);
                            }
                        }
                        _ => anomalies.push(format!("ACK tanpa pasangan/endpoint salah txid={txid} cmd={command_id} ep_ok={ep_ok}")),
                    }
                }
                Some(_) => {}
                None => anomalies.push("rekaman stream rusak".into()),
            }
        }

        // ---------------------------------------------- DATAGRAM masuk
        loop {
            let n = match c.dgram_recv(&mut sbuf) {
                Ok(n) => n,
                Err(_) => break,
            };
            match Dgram::decode(&sbuf[..n]) {
                Some(Dgram::Telemetry { sample_no, ingress_ns, .. }) => {
                    // u(t) hanya diperbarui bila cap sumber lebih baru (analisis);
                    // di sini cukup ditandai.
                    let flag = match last_sample {
                        Some((s, _)) if sample_no == s => "dup",
                        Some((_, ing)) if ingress_ns < ing => "out_of_order",
                        _ => "",
                    };
                    if flag.is_empty() {
                        last_sample = Some((sample_no, ingress_ns));
                    }
                    row!(tel_csv, sample_no, ingress_ns, now, flag);
                }
                Some(Dgram::VideoFrag { frame_id, idx, cnt, key, payload, .. }) => {
                    for ev in reasm.insert(frame_id, idx, cnt, key, payload, now) {
                        match ev {
                            Event::Complete { frame_id, key, data, first_ns, nfrags } => {
                                row!(vid_csv, frame_id, key as u8, "complete", nfrags, nfrags, first_ns, now, data.len());
                                if dec.is_some() {
                                    if dec_buf.len() > 8 << 20 {
                                        dec_dropped += 1;
                                    } else {
                                        dec_buf.extend_from_slice(&frame_id.to_le_bytes());
                                        dec_buf.push(key as u8);
                                        dec_buf.extend_from_slice(&(data.len() as u32).to_le_bytes());
                                        dec_buf.extend_from_slice(&now.to_le_bytes());
                                        dec_buf.extend_from_slice(&data);
                                    }
                                }
                            }
                            Event::Expired { frame_id, got, cnt, first_ns } => {
                                row!(vid_csv, frame_id, "", "expired", got, cnt, first_ns, now, 0);
                            }
                        }
                    }
                }
                _ => {}
            }
        }
        if let Some(s) = dec.as_mut() {
            while !dec_buf.is_empty() {
                match s.write(&dec_buf) {
                    Ok(n) if n > 0 => {
                        dec_buf.drain(..n);
                    }
                    _ => break,
                }
            }
        }

        // ---------------------------------------------- probe terjadwal + HEARTBEAT
        if let Some(t) = t0 {
            while next_probe < n_probes && now >= probes[next_probe].t_sched {
                let p = &mut probes[next_probe];
                let pl = mavlink::command_long_payload(p.command_id, tgt_sys, tgt_comp, [0.0; 7]);
                let mav = mavlink::pack_v2(seq, sysid, compid, mavlink::MSG_COMMAND_LONG, &pl);
                seq = seq.wrapping_add(1);
                stream_pending.extend_from_slice(&Record::Cmd { run_hash: rh, txid: p.txid, command_id: p.command_id, mav }.encode());
                p.t_release = Some(mono_ns()); // waktu awal RTT (Subbab 3.2.2)
                next_probe += 1;
            }
            if now >= hb_next {
                let hb = mavlink::pack_v2(seq, sysid, compid, mavlink::MSG_HEARTBEAT, &mavlink::heartbeat_payload_gcs());
                seq = seq.wrapping_add(1);
                let _ = c.dgram_send(&Dgram::GcsHeartbeat { mav: hb }.encode());
                hb_next += 1_000_000_000;
            }
            if now >= next_stat {
                next_stat = now + 200_000_000;
                if let Some(ps) = c.path_stats().next() {
                    row!(conn_csv, now, format!("{:.3}", ps.rtt.as_secs_f64() * 1e3), ps.cwnd, ps.recv_bytes, ps.sent_bytes, ps.lost, ps.dgram_recv);
                }
            }
            let end = t + ((measure_s + drain_s) * 1e9) as u64;
            if now >= end && !c.is_closed() {
                let _ = c.close(true, 0x0, b"run selesai");
            }
        }
        if !stream_pending.is_empty() {
            if let Ok(n) = c.stream_send(STREAM_ID, &stream_pending, false) {
                stream_pending.drain(..n);
            }
        }
        packetize(c, &mut pacer, &mut out);
        pacer.flush(&sock);
        quic_deadline = None;

        if c.is_closed() {
            break;
        }
    }

    // ---------------------------------------------- finalisasi probes.csv
    let mut counts = [0u32; 5]; // ok, late, wrong_result, none, unreleased
    for (i, p) in probes.iter().enumerate() {
        let rtt = match (p.t_release, p.t_ack) {
            (Some(r), Some(k)) => Some(k.saturating_sub(r)),
            _ => None,
        };
        let status = match (p.t_release, rtt, p.result) {
            (None, _, _) => "unreleased",
            (_, None, _) => "none",
            (_, Some(r), _) if r > deadline_ns => "late",
            (_, _, Some(res)) if res != MAV_RESULT_UNSUPPORTED || p.ack_command != Some(p.command_id) => "wrong_result",
            _ => "ok",
        };
        counts[match status { "ok" => 0, "late" => 1, "wrong_result" => 2, "none" => 3, _ => 4 }] += 1;
        row!(probes_csv, i, p.txid, p.command_id, p.t_sched,
            p.t_release.map(|v| v.to_string()).unwrap_or_default(),
            p.t_ack.map(|v| v.to_string()).unwrap_or_default(),
            p.adapter_ns.map(|v| v.to_string()).unwrap_or_default(),
            rtt.map(|v| format!("{:.3}", v as f64 / 1e6)).unwrap_or_default(),
            p.result.map(|v| v.to_string()).unwrap_or_default(),
            p.ack_command.map(|v| v.to_string()).unwrap_or_default(),
            p.ndup, status);
    }
    probes_csv.flush();
    tel_csv.flush();
    vid_csv.flush();
    conn_csv.flush();
    let c = conn.as_ref().unwrap();
    let summary = format!(
        "{{\"run_id\":{},\"treatment_code\":{},\"probes\":{},\"ok\":{},\"late\":{},\"wrong_result\":{},\"none\":{},\"unreleased\":{},\
\"frag_duplicates\":{},\"decoder_connected\":{},\"decoder_dropped_frames\":{},\"peer_error\":{},\"anomalies\":[{}]}}",
        json_str(&run_id), hello.map(|h| h.1.to_string()).unwrap_or("null".into()), probes.len(),
        counts[0], counts[1], counts[2], counts[3], counts[4], reasm.duplicates, dec.is_some(), dec_dropped,
        json_str(&c.peer_error().map(|e| format!("{e:?}")).unwrap_or_default()),
        anomalies.iter().take(200).map(|s| json_str(s)).collect::<Vec<_>>().join(","),
    );
    std::fs::write(out_dir.join("gcs_summary.json"), summary).unwrap();
}
