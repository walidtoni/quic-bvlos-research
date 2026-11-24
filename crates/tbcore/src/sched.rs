//! Antrean aplikasi companion dan **mekanisme P** (Subbab 3.3.1).
//!
//! Tiga kelas: COMMAND_ACK (reliable stream), telemetri dan video (DATAGRAM).
//! Kebijakan dasar yang IDENTIK pada keempat konfigurasi (Batasan 1.3 butir 10):
//! - telemetri *latest-only*: sampel baru mengganti sampel yang masih menunggu,
//!   dan sampel pengganti memakai waktu masuk barunya;
//! - video dibuang **per frame** bila umur frame > `video_max_age_ns` (300 ms)
//!   atau bila batas memori antrean video terlampaui (frame tertua dibuang).
//!
//! Yang dibedakan oleh mekanisme P HANYA urutan pemilihan kelas:
//! - `Policy::Fifo`     : unit dengan waktu masuk paling awal (seri → nomor urut);
//! - `Policy::Priority` : ACK > telemetri > video, FIFO di dalam kelas.
//! Kebijakan non-preemptive: unit yang sudah diserahkan ke QUIC tidak ditarik.

use crate::config::Policy;
use std::collections::VecDeque;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Class {
    Ack = 0,
    Tel = 1,
    Vid = 2,
}

impl Class {
    pub fn name(self) -> &'static str {
        match self {
            Class::Ack => "ack",
            Class::Tel => "tel",
            Class::Vid => "vid",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Unit {
    /// Nomor urut global (untuk pemutus seri FIFO dan log `queues.csv`).
    pub uid: u64,
    pub class: Class,
    pub enq_ns: u64,
    /// Byte yang akan diserahkan ke QUIC (sudah berupa DATAGRAM/rekaman stream).
    pub data: Vec<u8>,
    /// Identitas sumber: txid (ACK), sample_no (telemetri), frame_id (video).
    pub key: u64,
    pub frag_idx: u16,
    pub frag_cnt: u16,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum DropReason {
    TelReplaced,
    VideoExpired,
    VideoOverflow,
}

impl DropReason {
    pub fn name(&self) -> &'static str {
        match self {
            DropReason::TelReplaced => "tel_replaced",
            DropReason::VideoExpired => "video_expired",
            DropReason::VideoOverflow => "video_overflow",
        }
    }
}

#[derive(Clone, Debug)]
pub struct DropEvent {
    pub uid: u64,
    pub class: Class,
    pub key: u64,
    pub enq_ns: u64,
    pub bytes: usize,
    pub reason: DropReason,
}

pub struct AppQueues {
    pub policy: Policy,
    pub video_max_age_ns: u64,
    pub video_max_bytes: usize,
    next_uid: u64,
    ack: VecDeque<Unit>,
    tel: Option<Unit>,
    vid: VecDeque<Unit>,
    vid_bytes: usize,
}

impl AppQueues {
    pub fn new(policy: Policy, video_max_age_ns: u64, video_max_bytes: usize) -> Self {
        AppQueues {
            policy,
            video_max_age_ns,
            video_max_bytes,
            next_uid: 0,
            ack: VecDeque::new(),
            tel: None,
            vid: VecDeque::new(),
            vid_bytes: 0,
        }
    }

    fn uid(&mut self) -> u64 {
        self.next_uid += 1;
        self.next_uid
    }

    pub fn push_ack(&mut self, txid: u64, data: Vec<u8>, now: u64) -> u64 {
        let uid = self.uid();
        self.ack.push_back(Unit { uid, class: Class::Ack, enq_ns: now, data, key: txid, frag_idx: 0, frag_cnt: 1 });
        uid
    }

    /// Telemetri latest-only. Mengembalikan (uid baru, unit lama yang diganti).
    pub fn push_tel(&mut self, sample_no: u64, data: Vec<u8>, now: u64) -> (u64, Option<DropEvent>) {
        let uid = self.uid();
        let old = self.tel.replace(Unit { uid, class: Class::Tel, enq_ns: now, data, key: sample_no, frag_idx: 0, frag_cnt: 1 });
        let ev = old.map(|u| DropEvent { uid: u.uid, class: u.class, key: u.key, enq_ns: u.enq_ns, bytes: u.data.len(), reason: DropReason::TelReplaced });
        (uid, ev)
    }

    /// Memasukkan seluruh fragmen satu frame dengan waktu masuk yang sama.
    pub fn push_video_frame(&mut self, frame_id: u64, frags: Vec<Vec<u8>>, now: u64) -> (Vec<u64>, Vec<DropEvent>) {
        let cnt = frags.len() as u16;
        let mut uids = Vec::with_capacity(frags.len());
        for (i, f) in frags.into_iter().enumerate() {
            let uid = self.uid();
            self.vid_bytes += f.len();
            self.vid.push_back(Unit { uid, class: Class::Vid, enq_ns: now, data: f, key: frame_id, frag_idx: i as u16, frag_cnt: cnt });
            uids.push(uid);
        }
        let mut drops = Vec::new();
        // Batas memori: buang frame tertua utuh, tetapi jangan frame yang baru masuk.
        while self.vid_bytes > self.video_max_bytes {
            let oldest = match self.vid.front() {
                Some(u) if u.key != frame_id => u.key,
                _ => break,
            };
            drops.extend(self.drop_frame(oldest, DropReason::VideoOverflow));
        }
        (uids, drops)
    }

    fn drop_frame(&mut self, frame_id: u64, reason: DropReason) -> Vec<DropEvent> {
        let mut out = Vec::new();
        let mut keep = VecDeque::with_capacity(self.vid.len());
        for u in self.vid.drain(..) {
            if u.key == frame_id {
                self.vid_bytes -= u.data.len();
                out.push(DropEvent { uid: u.uid, class: u.class, key: u.key, enq_ns: u.enq_ns, bytes: u.data.len(), reason: reason.clone() });
            } else {
                keep.push_back(u);
            }
        }
        self.vid = keep;
        out
    }

    /// Membuang frame video yang umurnya melewati batas. Bila sebagian fragmen
    /// frame sudah terkirim, sisa fragmen tetap dibuang (frame dianggap hilang).
    pub fn expire(&mut self, now: u64) -> Vec<DropEvent> {
        let mut out = Vec::new();
        while let Some(front) = self.vid.front() {
            if now.saturating_sub(front.enq_ns) > self.video_max_age_ns {
                let fid = front.key;
                out.extend(self.drop_frame(fid, DropReason::VideoExpired));
            } else {
                break;
            }
        }
        out
    }

    /// Memilih kelas berikutnya. `admissible[c]` = transport untuk kelas c
    /// sedang dapat menerima satu unit (backpressure, Subbab 3.3.1).
    /// Prioritas bersifat non-preemptive dan *work-conserving*: kelas tertinggi
    /// yang dapat diterima transport dilayani lebih dulu.
    pub fn select(&self, admissible: [bool; 3]) -> Option<Class> {
        let heads: [Option<&Unit>; 3] = [self.ack.front(), self.tel.as_ref(), self.vid.front()];
        let classes = [Class::Ack, Class::Tel, Class::Vid];
        match self.policy {
            Policy::Priority => (0..3).find(|&i| heads[i].is_some() && admissible[i]).map(|i| classes[i]),
            // FIFO ketat: SATU antrean logis. Bila unit tertua belum dapat
            // diterima transport, tidak ada unit lain yang mendahuluinya
            // (head-of-line blocking yang menjadi ciri baseline B0).
            Policy::Fifo => (0..3)
                .filter(|&i| heads[i].is_some())
                .min_by_key(|&i| {
                    let u = heads[i].unwrap();
                    (u.enq_ns, u.uid)
                })
                .filter(|&i| admissible[i])
                .map(|i| classes[i]),
        }
    }

    pub fn pop(&mut self, c: Class) -> Option<Unit> {
        let u = match c {
            Class::Ack => self.ack.pop_front(),
            Class::Tel => self.tel.take(),
            Class::Vid => self.vid.pop_front(),
        };
        if let Some(ref x) = u {
            if x.class == Class::Vid {
                self.vid_bytes -= x.data.len();
            }
        }
        u
    }

    /// Umur frame tertua di antrean video (ms) — sinyal tambahan mekanisme A.
    pub fn oldest_video_age_ms(&self, now: u64) -> f64 {
        self.vid.front().map(|u| now.saturating_sub(u.enq_ns) as f64 / 1e6).unwrap_or(0.0)
    }

    pub fn oldest_ack_age_ms(&self, now: u64) -> f64 {
        self.ack.front().map(|u| now.saturating_sub(u.enq_ns) as f64 / 1e6).unwrap_or(0.0)
    }

    pub fn depth(&self) -> (usize, usize, usize, usize) {
        (self.ack.len(), self.tel.is_some() as usize, self.vid.len(), self.vid_bytes)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const ALL: [bool; 3] = [true, true, true];

    #[test]
    fn fifo_serves_by_arrival_time() {
        let mut q = AppQueues::new(Policy::Fifo, 300_000_000, 1 << 20);
        q.push_video_frame(1, vec![vec![0; 1000], vec![0; 1000]], 10);
        q.push_ack(5, vec![1], 20);
        q.push_tel(1, vec![2], 30);
        let order: Vec<Class> = std::iter::from_fn(|| q.select(ALL).map(|c| { q.pop(c); c })).collect();
        assert_eq!(order, vec![Class::Vid, Class::Vid, Class::Ack, Class::Tel]);
    }

    #[test]
    fn priority_serves_ack_then_tel_then_video() {
        let mut q = AppQueues::new(Policy::Priority, 300_000_000, 1 << 20);
        q.push_video_frame(1, vec![vec![0; 1000], vec![0; 1000]], 10);
        q.push_tel(1, vec![2], 30);
        q.push_ack(5, vec![1], 20);
        let order: Vec<Class> = std::iter::from_fn(|| q.select(ALL).map(|c| { q.pop(c); c })).collect();
        assert_eq!(order, vec![Class::Ack, Class::Tel, Class::Vid, Class::Vid]);
    }

    #[test]
    fn telemetry_latest_only_identical_in_both_policies() {
        for p in [Policy::Fifo, Policy::Priority] {
            let mut q = AppQueues::new(p, 300_000_000, 1 << 20);
            q.push_tel(1, vec![1], 0);
            let (_, ev) = q.push_tel(2, vec![2], 100);
            assert_eq!(ev.unwrap().reason, DropReason::TelReplaced);
            let u = q.pop(Class::Tel).unwrap();
            assert_eq!(u.key, 2);
            assert_eq!(u.enq_ns, 100, "sampel pengganti memakai waktu masuk barunya");
        }
    }

    #[test]
    fn video_expires_per_frame() {
        let mut q = AppQueues::new(Policy::Fifo, 300_000_000, 1 << 20);
        q.push_video_frame(1, vec![vec![0; 10]; 3], 0);
        q.push_video_frame(2, vec![vec![0; 10]; 2], 200_000_000);
        q.pop(Class::Vid); // satu fragmen frame 1 sudah terkirim
        let d = q.expire(301_000_000);
        assert_eq!(d.len(), 2, "sisa 2 fragmen frame 1 dibuang");
        assert!(d.iter().all(|e| e.key == 1 && e.reason == DropReason::VideoExpired));
        assert_eq!(q.depth().2, 2);
    }

    #[test]
    fn video_overflow_drops_oldest_whole_frame() {
        let mut q = AppQueues::new(Policy::Fifo, 300_000_000, 2500);
        q.push_video_frame(1, vec![vec![0; 1000]; 2], 0);
        let (_, d) = q.push_video_frame(2, vec![vec![0; 1000]; 2], 1);
        assert_eq!(d.len(), 2);
        assert!(d.iter().all(|e| e.key == 1));
        assert_eq!(q.depth().3, 2000);
    }

    #[test]
    fn fifo_is_strict_head_of_line() {
        let mut q = AppQueues::new(Policy::Fifo, 300_000_000, 1 << 20);
        q.push_video_frame(1, vec![vec![0; 1000]], 0);
        q.push_ack(5, vec![1], 10);
        // DATAGRAM tertahan (cwnd penuh): ACK yang lebih muda TIDAK boleh mendahului.
        assert_eq!(q.select([true, false, false]), None);
        let mut p = AppQueues::new(Policy::Priority, 300_000_000, 1 << 20);
        p.push_video_frame(1, vec![vec![0; 1000]], 0);
        p.push_ack(5, vec![1], 10);
        assert_eq!(p.select([true, false, false]), Some(Class::Ack));
    }

    #[test]
    fn admissibility_respected() {
        let mut q = AppQueues::new(Policy::Priority, 300_000_000, 1 << 20);
        q.push_ack(1, vec![1], 0);
        q.push_tel(1, vec![1], 1);
        // Stream sedang tertahan: unit DATAGRAM tetap dapat dilayani.
        assert_eq!(q.select([false, true, true]), Some(Class::Tel));
        assert_eq!(q.select([false, false, false]), None);
    }
}
