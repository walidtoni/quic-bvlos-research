//! companion — aplikasi komunikasi pada Raspberry Pi 4 (Gambar 3.1).
//!
//! Masukan:
//!   * MAVLink lokal dari adapter PC (UDP, tanpa `tc`): telemetri ber-cap ingress
//!     PC dan COMMAND_ACK yang sudah dipasangkan dengan `transaction_id`.
//!   * Frame H.264 dari `encoder.py` (Unix socket) atau generator sintetis.
//!   * Perintah probe dan HEARTBEAT dari GCS (QUIC, melewati emulator).
//! Proses:
//!   * Mekanisme P (`tbcore::sched`), mekanisme A (`tbcore::rate`).
//!   * Backpressure: paling banyak satu unit DATAGRAM yang belum dipaketkan.
//! Keluaran (direktori `--out`): rate.csv, queues.csv, cmd_fwd.csv, companion_summary.json
//!
//! Contoh (B2, Pi):
//!   companion --treatment B2 --server 10.20.0.2:4433 --ca certs/ca.pem \
//!     --adapter 10.10.0.1:14601 --local-bind 0.0.0.0:14600 --rtt-ref-ms 72.4 \
//!     --video encoder --enc-sock /run/tb/enc.sock --instr 10.10.0.1:15000 \
//!     --run-id blk1-B2-M2 --out /home/pi/tb/runs/blk1-B2-M2 --max-duration-s 120

#[path = "../../quic_common.rs"]
mod quic_common;

use quic_common::*;
use std::io::{Read, Write};
use std::net::{SocketAddr, UdpSocket};
use std::os::fd::AsRawFd;
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::PathBuf;
use std::time::{Duration, Instant};
use tbcore::clock::mono_ns;
use tbcore::config::{RateMode, Treatment};
use tbcore::csvlog::Csv;
use tbcore::rate::{RateCfg, RateController};
use tbcore::sched::{AppQueues, Class, DropEvent};
use tbcore::sys::{json_str, poll_readable, urandom, Args};
use tbcore::wire::{run_hash, Dgram, Local, Record, RecordReader, VIDEO_HDR};
use tbcore::{frag, row};

const STREAM_ID: u64 = 0;
const EVAL_MS: u64 = 200;

/// Sumber video sintetis untuk pengembangan tanpa GStreamer (BUKAN data utama).
struct SynthVideo {
    fps: f64,
    gop: u32,
    next_ns: u64,
    n: u32,
}

impl SynthVideo {
    fn frame(&mut self, target_bps: f64) -> (bool, Vec<u8>) {
        let key = self.n % self.gop == 0;
        let avg = target_bps / 8.0 / self.fps;
        // Bobot IDR = 3× rata-rata, P-frame disesuaikan agar rerata GOP = target.
        let w_p = (self.gop as f64 - 3.0) / (self.gop as f64 - 1.0);
        let size = (avg * if key { 3.0 } else { w_p }).max(200.0) as usize;
        let mut v = vec![0u8; size];
        v[..4].copy_from_slice(&self.n.to_le_bytes());
        self.n += 1;
        self.next_ns += (1e9 / self.fps) as u64;
        (key, v)
    }
}

struct Encoder {
    listener: UnixListener,
    stream: Option<UnixStream>,
    buf: Vec<u8>,
}

/// Pesan dari encoder.py: b"AU" | u8 key | u32 len | u64 pts_ns(Pi) | data
fn parse_au(buf: &mut Vec<u8>) -> Option<(bool, u64, Vec<u8>)> {
    if buf.len() < 15 {
        return None;
    }
    assert_eq!(&buf[0..2], b"AU", "protokol encoder rusak");
    let key = buf[2] != 0;
    let len = u32::from_le_bytes(buf[3..7].try_into().unwrap()) as usize;
    let pts = u64::from_le_bytes(buf[7..15].try_into().unwrap());
    if buf.len() < 15 + len {
        return None;
    }
    let data = buf[15..15 + len].to_vec();
    buf.drain(..15 + len);
    Some((key, pts, data))
}

#[derive(Default)]
struct Interval {
    enq_units: u64,
    enc_bytes: u64,
    enc_frames: u64,
    vid_drop_bytes: u64,
    handed: [u64; 3],
    net_sent_prev: u64,
}

fn main() {
    let a = Args::from_env();
    let treatment: Treatment = a.req("treatment").parse().unwrap();
    let run_id = a.req("run-id");
    let out_dir = PathBuf::from(a.req("out"));
    std::fs::create_dir_all(&out_dir).unwrap();
    let server: SocketAddr = a.req("server").parse().unwrap();
    let adapter: SocketAddr = a.req("adapter").parse().unwrap();
    let instr: Option<SocketAddr> = a.get("instr").map(|s| s.parse().unwrap());
    let fps = a.f64_or("fps", 30.0);
    let gop = a.u64_or("gop", 30) as u32;
    let max_dur = Duration::from_secs(a.u64_or("max-duration-s", 120));
    let video_mode = a.or("video", "encoder");

    // ---- mekanisme A
    let mut rcfg = RateCfg::proposal_default(treatment.rate_mode() == RateMode::Adaptive, a.f64_or("rtt-ref-ms", f64::NAN), fps);
    rcfg.fixed_bps = a.f64_or("fixed-bps", 2.5e6);
    rcfg.max_bps = a.f64_or("max-bps", 2.5e6);
    rcfg.min_bps = a.f64_or("min-bps", 0.5e6);
    rcfg.inc_rule = a.or("inc-rule", "median").parse().unwrap();
    if rcfg.enabled {
        assert!(rcfg.rtt_ref_ms.is_finite(), "--rtt-ref-ms wajib untuk B1b/B2 (hasil kalibrasi)");
    }
    let mut ctl = RateController::new(rcfg.clone());

    // ---- mekanisme P + kebijakan dasar identik
    let mut q = AppQueues::new(
        treatment.policy(),
        a.u64_or("video-max-age-ms", 300) * 1_000_000,
        a.u64_or("video-max-bytes", 1 << 20) as usize,
    );

    // ---- socket
    let qsock = UdpSocket::bind(a.or("bind", "0.0.0.0:0")).unwrap();
    qsock.set_nonblocking(true).unwrap();
    let lsock = UdpSocket::bind(a.or("local-bind", "0.0.0.0:14600")).unwrap();
    lsock.set_nonblocking(true).unwrap();
    let isock = UdpSocket::bind("0.0.0.0:0").unwrap();
    isock.set_nonblocking(true).unwrap();

    let mut enc: Option<Encoder> = None;
    let mut synth: Option<SynthVideo> = None;
    if video_mode == "encoder" {
        let path = a.or("enc-sock", "/run/tb/enc.sock");
        let _ = std::fs::remove_file(&path);
        let l = UnixListener::bind(&path).unwrap();
        l.set_nonblocking(true).unwrap();
        enc = Some(Encoder { listener: l, stream: None, buf: Vec::new() });
    } else if video_mode == "synthetic" {
        synth = Some(SynthVideo { fps, gop, next_ns: 0, n: 0 });
    } // "none": tanpa video (kalibrasi RTT_ref, Tabel 3.4)

    // ---- QUIC: verifikasi sertifikat server WAJIB
    let mut cfg = base_config(4);
    cfg.verify_peer(true);
    cfg.load_verify_locations_from_file(&a.req("ca")).expect("CA tidak dapat dibaca");
    let scid_bytes = urandom(quiche::MAX_CONN_ID_LEN);
    let scid = quiche::ConnectionId::from_ref(&scid_bytes);
    let local = qsock.local_addr().unwrap();
    let sni = a.or("sni", "gcs.testbed");
    let mut conn = quiche::connect(Some(&sni), &scid, local, server, &mut cfg).unwrap();
    if let Ok(p) = std::env::var("SSLKEYLOGFILE") {
        if let Ok(f) = std::fs::OpenOptions::new().create(true).append(true).open(p) {
            conn.set_keylog(Box::new(f));
        }
    }

    // ---- log
    let mut rate_csv = Csv::create(&out_dir.join("rate.csv"), &[
        "t_ns", "target_bps", "enc_bytes", "enc_frames", "enq_units", "vid_drop_bytes", "handed_ack_bytes",
        "handed_tel_bytes", "handed_vid_bytes", "net_sent_bytes", "rtt_sm_ms", "min_rtt_ms", "rttvar_ms",
        "cwnd", "q_ms", "rtt_fresh", "video_age_ms", "ack_age_ms", "vid_frags", "vid_queue_bytes",
        "action", "high", "low", "lost_pkts",
    ]).unwrap();
    let mut queues_csv = Csv::create(&out_dir.join("queues.csv"), &[
        "t_ns", "event", "uid", "class", "key", "frag_idx", "frag_cnt", "bytes", "enq_ns", "reason",
    ]).unwrap();
    let mut cmd_csv = Csv::create(&out_dir.join("cmd_fwd.csv"), &["txid", "command_id", "t_rx_quic_ns", "t_fwd_local_ns"]).unwrap();

    let mut buf = vec![0u8; 65535];
    let mut out = vec![0u8; MAX_UDP_PAYLOAD];
    let mut sbuf = vec![0u8; 65535];
    let mut pacer = Pacer::default();
    let mut reader = RecordReader::default();
    let mut stream_pending: Vec<u8> = Vec::new();
    let mut hello_sent = false;
    let mut frame_id: u32 = 0;
    let mut iv = Interval::default();
    let mut last_rtt: Option<f64> = None;
    let mut last_target_sent = -1.0f64;
    let start = Instant::now();
    let t_start_ns = mono_ns();
    let mut next_eval = t_start_ns;
    let mut quic_deadline: Option<Instant> = None;
    let mut errors: Vec<String> = Vec::new();
    let mut counters = [0u64; 8]; // tel_in, ack_in, cmd_in, hb_in, frames_in, drops, dgram_err, stream_err

    let log_drop = |csv: &mut Csv, iv: &mut Interval, now: u64, d: &DropEvent| {
        if d.class == Class::Vid {
            iv.vid_drop_bytes += d.bytes as u64;
        }
        row!(csv, now, "drop", d.uid, d.class.name(), d.key, "", "", d.bytes, d.enq_ns, d.reason.name());
    };

    packetize(&mut conn, &mut pacer, &mut out);
    pacer.flush(&qsock);

    loop {
        // ------------------------------------------------ menunggu kejadian
        let mut fds = vec![qsock.as_raw_fd(), lsock.as_raw_fd()];
        if let Some(e) = &enc {
            fds.push(e.stream.as_ref().map(|s| s.as_raw_fd()).unwrap_or(e.listener.as_raw_fd()));
        }
        if quic_deadline.is_none() {
            quic_deadline = conn.timeout().map(|d| Instant::now() + d);
        }
        let synth_due = synth.as_ref().map(|s| {
            let now = mono_ns();
            Instant::now() + Duration::from_nanos(s.next_ns.saturating_sub(now))
        });
        let wait = wait_ms(&[quic_deadline, pacer.next_release(), synth_due], 2);
        let ready = poll_readable(&fds, wait);

        // ------------------------------------------------ QUIC masuk
        if ready[0] {
            recv_all(&mut conn, &qsock, &mut buf);
            quic_deadline = None;
        }
        if let Some(d) = quic_deadline {
            if Instant::now() >= d {
                conn.on_timeout();
            }
        }
        let now = mono_ns();

        if conn.is_established() && !hello_sent {
            let h = Record::Hello { run_hash: run_hash(&run_id), treatment: treatment.code() }.encode();
            stream_pending.extend_from_slice(&h);
            hello_sent = true;
        }

        // Rekaman stream dari GCS: perintah probe.
        let readable: Vec<u64> = conn.readable().collect();
        for s in readable {
            while let Ok((n, _fin)) = conn.stream_recv(s, &mut sbuf) {
                if s == STREAM_ID {
                    reader.push(&sbuf[..n]);
                }
            }
        }
        while let Some(rec) = reader.next() {
            if let Some(Record::Cmd { run_hash: rh, txid, command_id, mav }) = rec {
                let lf = Local::Cmd { run_hash: rh, txid, command_id, mav }.encode();
                let _ = lsock.send_to(&lf, adapter);
                counters[2] += 1;
                row!(cmd_csv, txid, command_id, now, mono_ns());
            }
        }
        // DATAGRAM dari GCS: HEARTBEAT diteruskan ke SITL melalui adapter.
        loop {
            match conn.dgram_recv(&mut sbuf) {
                Ok(n) => {
                    if let Some(Dgram::GcsHeartbeat { mav }) = Dgram::decode(&sbuf[..n]) {
                        let _ = lsock.send_to(&Local::Hb { mav }.encode(), adapter);
                        counters[3] += 1;
                    }
                }
                Err(_) => break,
            }
        }

        // ------------------------------------------------ MAVLink lokal masuk
        loop {
            match lsock.recv_from(&mut buf) {
                Ok((n, _)) => match Local::decode(&buf[..n]) {
                    Some(Local::Tel { sample_no, ingress_ns, mav }) => {
                        // Cap ingress PC diteruskan tanpa diubah.
                        let d = Dgram::Telemetry { sample_no, ingress_ns, mav }.encode();
                        let len = d.len();
                        let (uid, old) = q.push_tel(sample_no as u64, d, now);
                        row!(queues_csv, now, "enq", uid, "tel", sample_no, 0, 1, len, now, "");
                        if let Some(o) = old {
                            log_drop(&mut queues_csv, &mut iv, now, &o);
                        }
                        iv.enq_units += 1;
                        counters[0] += 1;
                    }
                    Some(Local::Ack { txid, command_id, result, adapter_ns, mav }) => {
                        let r = Record::Ack { txid, command_id, result, adapter_ns, mav }.encode();
                        let len = r.len();
                        let uid = q.push_ack(txid, r, now);
                        row!(queues_csv, now, "enq", uid, "ack", txid, 0, 1, len, now, "");
                        iv.enq_units += 1;
                        counters[1] += 1;
                    }
                    _ => {}
                },
                Err(_) => break,
            }
        }

        // ------------------------------------------------ video masuk
        let max_payload = conn.dgram_max_writable_len().unwrap_or(1150).saturating_sub(VIDEO_HDR).max(256);
        let mut new_frames: Vec<(bool, u64, Vec<u8>)> = Vec::new();
        if let Some(e) = enc.as_mut() {
            if e.stream.is_none() {
                if let Ok((s, _)) = e.listener.accept() {
                    s.set_nonblocking(true).unwrap();
                    e.stream = Some(s);
                    last_target_sent = -1.0;
                }
            }
            if let Some(s) = e.stream.as_mut() {
                let mut tmp = [0u8; 65536];
                loop {
                    match s.read(&mut tmp) {
                        Ok(0) => {
                            errors.push("encoder terputus".into());
                            e.stream = None;
                            break;
                        }
                        Ok(n) => e.buf.extend_from_slice(&tmp[..n]),
                        Err(_) => break,
                    }
                }
                while let Some(f) = parse_au(&mut e.buf) {
                    new_frames.push(f);
                }
            }
        }
        if let Some(sv) = synth.as_mut() {
            if sv.next_ns == 0 {
                sv.next_ns = now;
            }
            while now >= sv.next_ns {
                let (k, d) = sv.frame(ctl.target_bps());
                new_frames.push((k, now, d));
            }
        }
        for (key, pts, data) in new_frames {
            iv.enc_bytes += data.len() as u64;
            iv.enc_frames += 1;
            counters[4] += 1;
            let parts = frag::split(&data, max_payload);
            let cnt = parts.len() as u16;
            let dgrams: Vec<Vec<u8>> = parts
                .into_iter()
                .enumerate()
                .map(|(i, p)| Dgram::VideoFrag { frame_id, idx: i as u16, cnt, key, enc_ns: pts, payload: p }.encode())
                .collect();
            let sizes: Vec<usize> = dgrams.iter().map(|d| d.len()).collect();
            iv.enq_units += dgrams.len() as u64;
            let (uids, drops) = q.push_video_frame(frame_id as u64, dgrams, now);
            for (i, uid) in uids.iter().enumerate() {
                row!(queues_csv, now, "enq", uid, "vid", frame_id, i, cnt, sizes[i], now, if key { "key" } else { "" });
            }
            for d in &drops {
                log_drop(&mut queues_csv, &mut iv, now, d);
            }
            frame_id = frame_id.wrapping_add(1);
        }

        for d in q.expire(now) {
            log_drop(&mut queues_csv, &mut iv, now, &d);
            counters[5] += 1;
        }

        // ------------------------------------------------ pengisian transport
        if conn.is_established() {
            for _ in 0..4096 {
                if !stream_pending.is_empty() {
                    match conn.stream_send(STREAM_ID, &stream_pending, false) {
                        Ok(n) => {
                            stream_pending.drain(..n);
                        }
                        Err(quiche::Error::Done) => {}
                        Err(e) => {
                            counters[7] += 1;
                            errors.push(format!("stream_send: {e:?}"));
                            stream_pending.clear();
                        }
                    }
                }
                let dg_free = conn.dgram_send_queue_len() == 0;
                let adm = [stream_pending.is_empty(), dg_free, dg_free];
                let Some(c) = q.select(adm) else {
                    packetize(&mut conn, &mut pacer, &mut out);
                    break;
                };
                let u = q.pop(c).unwrap();
                let t = mono_ns();
                iv.handed[c as usize] += u.data.len() as u64;
                row!(queues_csv, t, "deq", u.uid, c.name(), u.key, u.frag_idx, u.frag_cnt, u.data.len(), u.enq_ns, "");
                match c {
                    Class::Ack => {
                        stream_pending.extend_from_slice(&u.data);
                        if let Ok(n) = conn.stream_send(STREAM_ID, &stream_pending, false) {
                            stream_pending.drain(..n);
                        }
                    }
                    _ => {
                        if let Err(e) = conn.dgram_send(&u.data) {
                            counters[6] += 1;
                            row!(queues_csv, t, "drop", u.uid, c.name(), u.key, u.frag_idx, u.frag_cnt, u.data.len(), u.enq_ns, format!("dgram_err:{e:?}"));
                        }
                    }
                }
                // Satu unit per kesempatan pengisian: paketkan sebelum unit berikutnya.
                packetize(&mut conn, &mut pacer, &mut out);
                if conn.dgram_send_queue_len() > 0 && q.select([stream_pending.is_empty(), false, false]).is_none() {
                    break; // dibatasi cwnd/pacing
                }
            }
        } else {
            packetize(&mut conn, &mut pacer, &mut out);
        }
        pacer.flush(&qsock);
        quic_deadline = None;

        // ------------------------------------------------ evaluasi 200 ms
        let now = mono_ns();
        if now >= next_eval {
            next_eval += EVAL_MS * 1_000_000;
            let ps = conn.path_stats().next();
            let (rtt, min_rtt, rttvar, cwnd, sent_b, lost) = match &ps {
                Some(p) => (
                    Some(p.rtt.as_secs_f64() * 1e3),
                    p.min_rtt.map(|d| d.as_secs_f64() * 1e3).unwrap_or(f64::NAN),
                    p.rttvar.as_secs_f64() * 1e3,
                    p.cwnd,
                    p.sent_bytes,
                    p.lost,
                ),
                None => (None, f64::NAN, f64::NAN, 0, 0, 0),
            };
            let rtt = if conn.is_established() { rtt } else { None };
            let fresh = rtt.is_some() && rtt != last_rtt;
            last_rtt = rtt;
            let age = q.oldest_video_age_ms(now);
            let d = ctl.evaluate(now as f64 / 1e6, rtt, fresh, age);
            if (d.target_bps - last_target_sent).abs() > 1.0 {
                if let Some(s) = enc.as_mut().and_then(|e| e.stream.as_mut()) {
                    if s.write_all(format!("BITRATE {}\n", d.target_bps.round() as u64).as_bytes()).is_ok() {
                        last_target_sent = d.target_bps;
                    }
                } else if synth.is_some() {
                    last_target_sent = d.target_bps;
                }
            }
            let (_, _, nfr, vbytes) = q.depth();
            let net = sent_b.saturating_sub(iv.net_sent_prev);
            iv.net_sent_prev = sent_b;
            let fields = [
                now.to_string(), format!("{:.0}", d.target_bps), iv.enc_bytes.to_string(), iv.enc_frames.to_string(), iv.enq_units.to_string(),
                iv.vid_drop_bytes.to_string(), iv.handed[0].to_string(), iv.handed[1].to_string(), iv.handed[2].to_string(),
                net.to_string(), rtt.map(|v| format!("{v:.3}")).unwrap_or_default(), format!("{min_rtt:.3}"), format!("{rttvar:.3}"),
                cwnd.to_string(), d.q_ms.map(|v| format!("{v:.3}")).unwrap_or_default(), (fresh as u8).to_string(),
                format!("{age:.1}"), format!("{:.1}", q.oldest_ack_age_ms(now)), nfr.to_string(), vbytes.to_string(),
                d.action.name().to_string(), (d.high_cond as u8).to_string(), (d.low_cond as u8).to_string(), lost.to_string(),
            ];
            rate_csv.row(&fields);
            if let Some(dst) = instr {
                let line = format!("RATE,{},{}", run_id, fields.join(","));
                let _ = isock.send_to(line.as_bytes(), dst);
            }
            iv = Interval { net_sent_prev: iv.net_sent_prev, ..Default::default() };
        }

        if conn.is_closed() {
            break;
        }
        if start.elapsed() > max_dur {
            let _ = conn.close(true, 0x0, b"max duration");
            packetize(&mut conn, &mut pacer, &mut out);
            pacer.flush(&qsock);
            errors.push("max-duration tercapai".into());
            break;
        }
    }

    rate_csv.flush();
    queues_csv.flush();
    cmd_csv.flush();
    let peer_err = conn.peer_error().map(|e| format!("{e:?}")).unwrap_or_default();
    let local_err = conn.local_error().map(|e| format!("{e:?}")).unwrap_or_default();
    let summary = format!(
        "{{\"run_id\":{},\"treatment\":\"{}\",\"policy\":\"{:?}\",\"rate_mode\":\"{:?}\",\"rtt_ref_ms\":{},\"inc_rule\":\"{}\",\"established\":{},\
\"peer_cert_verified\":{},\"tel_in\":{},\"ack_in\":{},\"cmd_in\":{},\"hb_in\":{},\"frames_in\":{},\"video_frame_drops\":{},\
\"dgram_errors\":{},\"stream_errors\":{},\"udp_pkts\":{},\"udp_bytes\":{},\"udp_send_errors\":{},\"max_udp_payload\":{},\
\"peer_error\":{},\"local_error\":{},\"errors\":[{}]}}",
        json_str(&run_id), treatment, treatment.policy(), treatment.rate_mode(),
        if rcfg.rtt_ref_ms.is_finite() { rcfg.rtt_ref_ms.to_string() } else { "null".into() },
        rcfg.inc_rule.name(),
        hello_sent, conn.peer_cert().is_some(), counters[0], counters[1], counters[2], counters[3], counters[4],
        counters[5], counters[6], counters[7], pacer.sent_pkts, pacer.sent_bytes, pacer.send_errors, MAX_UDP_PAYLOAD,
        json_str(&peer_err), json_str(&local_err),
        errors.iter().map(|e| json_str(e)).collect::<Vec<_>>().join(","),
    );
    std::fs::write(out_dir.join("companion_summary.json"), summary).unwrap();
    if !hello_sent {
        eprintln!("koneksi QUIC tidak pernah terbentuk (periksa rute/sertifikat): {local_err} {peer_err}");
        std::process::exit(2);
    }
}
