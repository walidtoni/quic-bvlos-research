//! Fragmentasi frame H.264 pada lapisan aplikasi (QUIC DATAGRAM tidak
//! memfragmentasi ulang payload, RFC 9221) dan perakitan di GCS dengan buffer
//! berukuran dan berumur terbatas (300 ms). Frame tidak lengkap dibuang utuh.

use std::collections::{BTreeMap, HashMap};

/// Memotong `frame` menjadi potongan ≤ `max_payload` byte.
pub fn split(frame: &[u8], max_payload: usize) -> Vec<Vec<u8>> {
    assert!(max_payload > 0);
    if frame.is_empty() {
        return vec![Vec::new()];
    }
    frame.chunks(max_payload).map(|c| c.to_vec()).collect()
}

struct Partial {
    cnt: u16,
    got: usize,
    parts: Vec<Option<Vec<u8>>>,
    first_ns: u64,
    key: bool,
}

#[derive(Debug, PartialEq)]
pub enum Event {
    Complete { frame_id: u32, key: bool, data: Vec<u8>, first_ns: u64, nfrags: u16 },
    Expired { frame_id: u32, got: usize, cnt: u16, first_ns: u64 },
}

pub struct Reassembler {
    max_age_ns: u64,
    max_frames: usize,
    pending: HashMap<u32, Partial>,
    order: BTreeMap<u64, Vec<u32>>, // first_ns → frame_ids (untuk kedaluwarsa)
    pub duplicates: u64,
}

impl Reassembler {
    pub fn new(max_age_ns: u64, max_frames: usize) -> Self {
        Reassembler { max_age_ns, max_frames, pending: HashMap::new(), order: BTreeMap::new(), duplicates: 0 }
    }

    pub fn insert(&mut self, frame_id: u32, idx: u16, cnt: u16, key: bool, payload: Vec<u8>, now: u64) -> Vec<Event> {
        let mut out = self.expire(now);
        if cnt == 0 || idx >= cnt {
            return out;
        }
        let p = self.pending.entry(frame_id).or_insert_with(|| {
            self.order.entry(now).or_default().push(frame_id);
            Partial { cnt, got: 0, parts: vec![None; cnt as usize], first_ns: now, key }
        });
        if p.cnt != cnt || p.parts[idx as usize].is_some() {
            self.duplicates += 1;
            return out;
        }
        p.parts[idx as usize] = Some(payload);
        p.got += 1;
        p.key |= key;
        if p.got == p.cnt as usize {
            let p = self.pending.remove(&frame_id).unwrap();
            if let Some(v) = self.order.get_mut(&p.first_ns) {
                v.retain(|f| *f != frame_id);
            }
            let mut data = Vec::new();
            for part in p.parts.into_iter().flatten() {
                data.extend_from_slice(&part);
            }
            out.push(Event::Complete { frame_id, key: p.key, data, first_ns: p.first_ns, nfrags: p.cnt });
        }
        // Batas ukuran buffer: buang frame tertua bila terlalu banyak.
        while self.pending.len() > self.max_frames {
            if let Some(ev) = self.pop_oldest() {
                out.push(ev);
            } else {
                break;
            }
        }
        out
    }

    fn pop_oldest(&mut self) -> Option<Event> {
        loop {
            let (&t, _) = self.order.iter().next()?;
            let ids = self.order.remove(&t).unwrap();
            for id in ids {
                if let Some(p) = self.pending.remove(&id) {
                    return Some(Event::Expired { frame_id: id, got: p.got, cnt: p.cnt, first_ns: p.first_ns });
                }
            }
        }
    }

    pub fn expire(&mut self, now: u64) -> Vec<Event> {
        let mut out = Vec::new();
        let cutoff = now.saturating_sub(self.max_age_ns);
        let old: Vec<u64> = self.order.range(..cutoff).map(|(k, _)| *k).collect();
        for t in old {
            for id in self.order.remove(&t).unwrap_or_default() {
                if let Some(p) = self.pending.remove(&id) {
                    out.push(Event::Expired { frame_id: id, got: p.got, cnt: p.cnt, first_ns: p.first_ns });
                }
            }
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn split_and_reassemble_out_of_order() {
        let frame: Vec<u8> = (0..3000u32).map(|x| x as u8).collect();
        let parts = split(&frame, 1200);
        assert_eq!(parts.len(), 3);
        let mut r = Reassembler::new(300_000_000, 64);
        assert!(r.insert(5, 2, 3, false, parts[2].clone(), 0).is_empty());
        assert!(r.insert(5, 0, 3, true, parts[0].clone(), 1).is_empty());
        let ev = r.insert(5, 1, 3, false, parts[1].clone(), 2);
        match &ev[0] {
            Event::Complete { frame_id, key, data, nfrags, .. } => {
                assert_eq!(*frame_id, 5);
                assert!(*key);
                assert_eq!(*nfrags, 3);
                assert_eq!(data, &frame);
            }
            _ => panic!(),
        }
    }

    #[test]
    fn incomplete_frame_expires_after_300ms() {
        let mut r = Reassembler::new(300_000_000, 64);
        r.insert(1, 0, 2, false, vec![1], 0);
        let ev = r.insert(2, 0, 1, false, vec![2], 301_000_000);
        assert!(ev.contains(&Event::Expired { frame_id: 1, got: 1, cnt: 2, first_ns: 0 }));
        assert!(ev.iter().any(|e| matches!(e, Event::Complete { frame_id: 2, .. })));
    }

    #[test]
    fn duplicate_fragment_counted_not_reused() {
        let mut r = Reassembler::new(300_000_000, 64);
        r.insert(1, 0, 2, false, vec![1], 0);
        r.insert(1, 0, 2, false, vec![1], 1);
        assert_eq!(r.duplicates, 1);
    }
}
