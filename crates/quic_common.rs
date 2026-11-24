//! Bagian QUIC yang dipakai bersama companion dan GCS (disertakan via
//! `#[path]`). Berisi konfigurasi transport yang identik pada keempat
//! konfigurasi perlakuan dan penahan paket (pacer) yang menghormati
//! `SendInfo::at` dari quiche.

use std::collections::VecDeque;
use std::net::{SocketAddr, UdpSocket};
use std::time::Instant;

pub const ALPN: &[u8] = b"tb-uav/1";
/// Ukuran payload UDP maksimum; dicatat di manifest. Aman untuk MTU 1500.
pub const MAX_UDP_PAYLOAD: usize = 1350;

/// Konfigurasi transport bersama (Batasan 1.3 butir 5–6): satu koneksi, TLS 1.3,
/// CUBIC, pacing aktif, DATAGRAM aktif.
pub fn base_config(dgram_send_queue: usize) -> quiche::Config {
    let mut c = quiche::Config::new(quiche::PROTOCOL_VERSION).expect("quiche config");
    c.set_application_protos(&[ALPN]).unwrap();
    c.set_max_idle_timeout(10_000);
    c.set_max_recv_udp_payload_size(MAX_UDP_PAYLOAD);
    c.set_max_send_udp_payload_size(MAX_UDP_PAYLOAD);
    c.set_initial_max_data(16 * 1024 * 1024);
    c.set_initial_max_stream_data_bidi_local(4 * 1024 * 1024);
    c.set_initial_max_stream_data_bidi_remote(4 * 1024 * 1024);
    c.set_initial_max_streams_bidi(8);
    c.set_initial_max_streams_uni(8);
    c.set_disable_active_migration(true);
    c.set_cc_algorithm(quiche::CongestionControlAlgorithm::CUBIC);
    c.enable_pacing(true);
    c.enable_dgram(true, 4096, dgram_send_queue);
    c
}

/// Antrean paket keluar yang dilepas sesuai waktu pacing quiche.
#[derive(Default)]
pub struct Pacer {
    q: VecDeque<(Instant, Vec<u8>, SocketAddr)>,
    pub sent_pkts: u64,
    pub sent_bytes: u64,
    pub send_errors: u64,
}

impl Pacer {
    pub fn push(&mut self, at: Instant, pkt: Vec<u8>, to: SocketAddr) {
        self.q.push_back((at, pkt, to));
    }
    pub fn flush(&mut self, sock: &UdpSocket) {
        let now = Instant::now();
        while let Some((at, _, _)) = self.q.front() {
            if *at > now {
                break;
            }
            let (_, pkt, to) = self.q.pop_front().unwrap();
            match sock.send_to(&pkt, to) {
                Ok(n) => {
                    self.sent_pkts += 1;
                    self.sent_bytes += n as u64;
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    // Penyangga socket penuh: kembalikan ke depan antrean.
                    self.q.push_front((now, pkt, to));
                    break;
                }
                Err(_) => self.send_errors += 1,
            }
        }
    }
    pub fn next_release(&self) -> Option<Instant> {
        self.q.front().map(|(at, _, _)| *at)
    }
    #[allow(dead_code)]
    pub fn len(&self) -> usize {
        self.q.len()
    }
}

/// Menarik semua paket yang dapat dibentuk quiche saat ini ke dalam pacer.
pub fn packetize(conn: &mut quiche::Connection, pacer: &mut Pacer, out: &mut [u8]) -> usize {
    let mut n = 0;
    loop {
        match conn.send(out) {
            Ok((len, info)) => {
                pacer.push(info.at, out[..len].to_vec(), info.to);
                n += 1;
            }
            Err(quiche::Error::Done) => break,
            Err(e) => {
                eprintln!("quiche send error: {e:?}");
                let _ = conn.close(false, 0x1, b"send error");
                break;
            }
        }
    }
    n
}

/// Membaca semua datagram UDP yang tersedia dan menyerahkannya ke quiche.
#[allow(dead_code)]
pub fn recv_all(conn: &mut quiche::Connection, sock: &UdpSocket, buf: &mut [u8]) -> usize {
    let local = sock.local_addr().unwrap();
    let mut n = 0;
    loop {
        match sock.recv_from(buf) {
            Ok((len, from)) => {
                let info = quiche::RecvInfo { from, to: local };
                if conn.recv(&mut buf[..len], info).is_ok() {
                    n += 1;
                }
            }
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => break,
            Err(e) => {
                eprintln!("recv_from: {e}");
                break;
            }
        }
    }
    n
}

/// Waktu hingga tenggat terdekat (ms) untuk poll(2), dibatasi [0, cap].
pub fn wait_ms(deadlines: &[Option<Instant>], cap_ms: i32) -> i32 {
    let now = Instant::now();
    let mut ms = cap_ms;
    for d in deadlines.iter().flatten() {
        let w = d.saturating_duration_since(now).as_millis() as i32;
        ms = ms.min(w);
    }
    ms.max(0)
}
