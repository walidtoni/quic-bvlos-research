//! Format pesan aplikasi (little-endian). Tiga jalur logis (Subbab 3.2.1):
//!
//! 1. **QUIC DATAGRAM** (melewati emulator): telemetri, fragmen video, HEARTBEAT GCS.
//! 2. **QUIC reliable stream 0** (melewati emulator): perintah probe dan COMMAND_ACK.
//! 3. **Local frame UDP** (adapter PC ⇄ companion Pi, TANPA `tc`): MAVLink lokal
//!    beserta cap ingress dan `transaction_id`.
//!
//! Format local frame juga diimplementasikan di `python/tb/localframe.py`;
//! keduanya diuji dengan vektor uji yang sama (lihat `tests` di bawah dan
//! `python/tests/test_localframe.py`).

use std::convert::TryInto;

// ---------------------------------------------------------------- utilitas
fn put_u16(b: &mut Vec<u8>, v: u16) {
    b.extend_from_slice(&v.to_le_bytes());
}
fn put_u32(b: &mut Vec<u8>, v: u32) {
    b.extend_from_slice(&v.to_le_bytes());
}
fn put_u64(b: &mut Vec<u8>, v: u64) {
    b.extend_from_slice(&v.to_le_bytes());
}
fn get_u16(b: &[u8], o: usize) -> Option<u16> {
    Some(u16::from_le_bytes(b.get(o..o + 2)?.try_into().ok()?))
}
fn get_u32(b: &[u8], o: usize) -> Option<u32> {
    Some(u32::from_le_bytes(b.get(o..o + 4)?.try_into().ok()?))
}
fn get_u64(b: &[u8], o: usize) -> Option<u64> {
    Some(u64::from_le_bytes(b.get(o..o + 8)?.try_into().ok()?))
}

// ---------------------------------------------------------------- DATAGRAM
pub const DG_TELEMETRY: u8 = 0x01;
pub const DG_VIDEO: u8 = 0x02;
pub const DG_GCS_HEARTBEAT: u8 = 0x03;

/// Ukuran header fragmen video: tag(1)+frame_id(4)+idx(2)+cnt(2)+flags(1)+enc_ns(8).
pub const VIDEO_HDR: usize = 18;

#[derive(Debug, Clone, PartialEq)]
pub enum Dgram {
    /// `ingress_ns` = cap CLOCK_MONOTONIC PC saat adapter menerima sampel dari
    /// SITL. Diteruskan TANPA diubah oleh companion (Subbab 3.2.3).
    Telemetry { sample_no: u32, ingress_ns: u64, mav: Vec<u8> },
    /// `enc_ns` = jam Pi (diagnostik internal saja, tidak dikurangkan dari jam PC).
    VideoFrag { frame_id: u32, idx: u16, cnt: u16, key: bool, enc_ns: u64, payload: Vec<u8> },
    GcsHeartbeat { mav: Vec<u8> },
}

impl Dgram {
    pub fn encode(&self) -> Vec<u8> {
        let mut b = Vec::new();
        match self {
            Dgram::Telemetry { sample_no, ingress_ns, mav } => {
                b.push(DG_TELEMETRY);
                put_u32(&mut b, *sample_no);
                put_u64(&mut b, *ingress_ns);
                b.extend_from_slice(mav);
            }
            Dgram::VideoFrag { frame_id, idx, cnt, key, enc_ns, payload } => {
                b.reserve(VIDEO_HDR + payload.len());
                b.push(DG_VIDEO);
                put_u32(&mut b, *frame_id);
                put_u16(&mut b, *idx);
                put_u16(&mut b, *cnt);
                b.push(if *key { 1 } else { 0 });
                put_u64(&mut b, *enc_ns);
                b.extend_from_slice(payload);
            }
            Dgram::GcsHeartbeat { mav } => {
                b.push(DG_GCS_HEARTBEAT);
                b.extend_from_slice(mav);
            }
        }
        b
    }

    pub fn decode(b: &[u8]) -> Option<Dgram> {
        match *b.first()? {
            DG_TELEMETRY => Some(Dgram::Telemetry {
                sample_no: get_u32(b, 1)?,
                ingress_ns: get_u64(b, 5)?,
                mav: b.get(13..)?.to_vec(),
            }),
            DG_VIDEO => Some(Dgram::VideoFrag {
                frame_id: get_u32(b, 1)?,
                idx: get_u16(b, 5)?,
                cnt: get_u16(b, 7)?,
                key: *b.get(9)? != 0,
                enc_ns: get_u64(b, 10)?,
                payload: b.get(VIDEO_HDR..)?.to_vec(),
            }),
            DG_GCS_HEARTBEAT => Some(Dgram::GcsHeartbeat { mav: b.get(1..)?.to_vec() }),
            _ => None,
        }
    }
}

// ---------------------------------------------------------------- STREAM
pub const SR_HELLO: u8 = 0x10;
pub const SR_CMD: u8 = 0x11;
pub const SR_ACK: u8 = 0x12;

/// Rekaman pada reliable stream 0. Dibingkai `u32 panjang | body`.
#[derive(Debug, Clone, PartialEq)]
pub enum Record {
    /// Dikirim companion saat koneksi dibuka: identitas run dan konfigurasi.
    Hello { run_hash: u64, treatment: u8 },
    /// Envelope perintah dari GCS (Subbab 3.2.2): run, transaction_id 64 bit,
    /// command_id, dan frame MAVLink COMMAND_LONG.
    Cmd { run_hash: u64, txid: u64, command_id: u16, mav: Vec<u8> },
    /// COMMAND_ACK yang sudah dipasangkan adapter dengan `txid`.
    /// `adapter_ns` = jam PC saat adapter menerima ACK dari SITL.
    Ack { txid: u64, command_id: u16, result: u8, adapter_ns: u64, mav: Vec<u8> },
}

impl Record {
    pub fn encode(&self) -> Vec<u8> {
        let mut body = Vec::new();
        match self {
            Record::Hello { run_hash, treatment } => {
                body.push(SR_HELLO);
                put_u64(&mut body, *run_hash);
                body.push(*treatment);
            }
            Record::Cmd { run_hash, txid, command_id, mav } => {
                body.push(SR_CMD);
                put_u64(&mut body, *run_hash);
                put_u64(&mut body, *txid);
                put_u16(&mut body, *command_id);
                body.extend_from_slice(mav);
            }
            Record::Ack { txid, command_id, result, adapter_ns, mav } => {
                body.push(SR_ACK);
                put_u64(&mut body, *txid);
                put_u16(&mut body, *command_id);
                body.push(*result);
                put_u64(&mut body, *adapter_ns);
                body.extend_from_slice(mav);
            }
        }
        let mut out = Vec::with_capacity(4 + body.len());
        put_u32(&mut out, body.len() as u32);
        out.extend_from_slice(&body);
        out
    }

    fn decode_body(b: &[u8]) -> Option<Record> {
        match *b.first()? {
            SR_HELLO => Some(Record::Hello { run_hash: get_u64(b, 1)?, treatment: *b.get(9)? }),
            SR_CMD => Some(Record::Cmd {
                run_hash: get_u64(b, 1)?,
                txid: get_u64(b, 9)?,
                command_id: get_u16(b, 17)?,
                mav: b.get(19..)?.to_vec(),
            }),
            SR_ACK => Some(Record::Ack {
                txid: get_u64(b, 1)?,
                command_id: get_u16(b, 9)?,
                result: *b.get(11)?,
                adapter_ns: get_u64(b, 12)?,
                mav: b.get(20..)?.to_vec(),
            }),
            _ => None,
        }
    }
}

/// Pengurai aliran byte stream menjadi rekaman utuh.
#[derive(Default)]
pub struct RecordReader {
    buf: Vec<u8>,
}

impl RecordReader {
    pub fn push(&mut self, data: &[u8]) {
        self.buf.extend_from_slice(data);
    }
    /// Mengambil satu rekaman lengkap bila tersedia. `Some(None)` = rekaman
    /// rusak (dilewati); `None` = data belum cukup.
    pub fn next(&mut self) -> Option<Option<Record>> {
        let len = get_u32(&self.buf, 0)? as usize;
        if self.buf.len() < 4 + len {
            return None;
        }
        let rec = Record::decode_body(&self.buf[4..4 + len]);
        self.buf.drain(..4 + len);
        Some(rec)
    }
}

// ---------------------------------------------------------------- LOCAL FRAME
pub const LF_MAGIC: [u8; 2] = *b"TB";
pub const LF_VER: u8 = 1;
pub const LF_TEL: u8 = 1;
pub const LF_ACK: u8 = 2;
pub const LF_CMD: u8 = 3;
pub const LF_HB: u8 = 4;

#[derive(Debug, Clone, PartialEq)]
pub enum Local {
    Tel { sample_no: u32, ingress_ns: u64, mav: Vec<u8> },
    Ack { txid: u64, command_id: u16, result: u8, adapter_ns: u64, mav: Vec<u8> },
    Cmd { run_hash: u64, txid: u64, command_id: u16, mav: Vec<u8> },
    Hb { mav: Vec<u8> },
}

impl Local {
    pub fn encode(&self) -> Vec<u8> {
        let mut b = Vec::with_capacity(64);
        b.extend_from_slice(&LF_MAGIC);
        match self {
            Local::Tel { sample_no, ingress_ns, mav } => {
                b.push(LF_TEL);
                b.push(LF_VER);
                put_u32(&mut b, *sample_no);
                put_u64(&mut b, *ingress_ns);
                b.extend_from_slice(mav);
            }
            Local::Ack { txid, command_id, result, adapter_ns, mav } => {
                b.push(LF_ACK);
                b.push(LF_VER);
                put_u64(&mut b, *txid);
                put_u16(&mut b, *command_id);
                b.push(*result);
                put_u64(&mut b, *adapter_ns);
                b.extend_from_slice(mav);
            }
            Local::Cmd { run_hash, txid, command_id, mav } => {
                b.push(LF_CMD);
                b.push(LF_VER);
                put_u64(&mut b, *run_hash);
                put_u64(&mut b, *txid);
                put_u16(&mut b, *command_id);
                b.extend_from_slice(mav);
            }
            Local::Hb { mav } => {
                b.push(LF_HB);
                b.push(LF_VER);
                b.extend_from_slice(mav);
            }
        }
        b
    }

    pub fn decode(b: &[u8]) -> Option<Local> {
        if b.get(0..2)? != LF_MAGIC || *b.get(3)? != LF_VER {
            return None;
        }
        let o = 4;
        match b[2] {
            LF_TEL => Some(Local::Tel {
                sample_no: get_u32(b, o)?,
                ingress_ns: get_u64(b, o + 4)?,
                mav: b.get(o + 12..)?.to_vec(),
            }),
            LF_ACK => Some(Local::Ack {
                txid: get_u64(b, o)?,
                command_id: get_u16(b, o + 8)?,
                result: *b.get(o + 10)?,
                adapter_ns: get_u64(b, o + 11)?,
                mav: b.get(o + 19..)?.to_vec(),
            }),
            LF_CMD => Some(Local::Cmd {
                run_hash: get_u64(b, o)?,
                txid: get_u64(b, o + 8)?,
                command_id: get_u16(b, o + 16)?,
                mav: b.get(o + 18..)?.to_vec(),
            }),
            LF_HB => Some(Local::Hb { mav: b.get(o..)?.to_vec() }),
            _ => None,
        }
    }
}

/// Hash FNV-1a 64-bit untuk `run_id` (string) agar muat di envelope biner.
/// Implementasi identik di `python/tb/localframe.py::run_hash`.
pub fn run_hash(run_id: &str) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in run_id.as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dgram_roundtrip() {
        let cases = vec![
            Dgram::Telemetry { sample_no: 7, ingress_ns: 123456789, mav: vec![1, 2, 3] },
            Dgram::VideoFrag { frame_id: 9, idx: 1, cnt: 3, key: true, enc_ns: 42, payload: vec![9; 100] },
            Dgram::GcsHeartbeat { mav: vec![0xFD, 9] },
        ];
        for c in cases {
            assert_eq!(Dgram::decode(&c.encode()).unwrap(), c);
        }
        assert_eq!(Dgram::VideoFrag { frame_id: 0, idx: 0, cnt: 1, key: false, enc_ns: 0, payload: vec![] }.encode().len(), VIDEO_HDR);
    }

    #[test]
    fn record_stream_reassembly() {
        let a = Record::Cmd { run_hash: 5, txid: 77, command_id: 50001, mav: vec![1, 2, 3, 4] };
        let b = Record::Ack { txid: 77, command_id: 50001, result: 3, adapter_ns: 99, mav: vec![5, 6] };
        let mut bytes = a.encode();
        bytes.extend(b.encode());
        let mut r = RecordReader::default();
        // Data datang terpotong-potong seperti pada stream QUIC.
        for chunk in bytes.chunks(3) {
            r.push(chunk);
        }
        assert_eq!(r.next(), Some(Some(a)));
        assert_eq!(r.next(), Some(Some(b)));
        assert_eq!(r.next(), None);
    }

    #[test]
    fn local_frame_vectors_match_python() {
        // Vektor ini juga diperiksa di python/tests/test_localframe.py.
        let f = Local::Tel { sample_no: 1, ingress_ns: 2, mav: vec![0xAA] };
        assert_eq!(f.encode(), vec![b'T', b'B', 1, 1, 1, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0xAA]);
        let a = Local::Ack { txid: 3, command_id: 4, result: 3, adapter_ns: 5, mav: vec![] };
        assert_eq!(Local::decode(&a.encode()).unwrap(), a);
        let c = Local::Cmd { run_hash: 6, txid: 7, command_id: 8, mav: vec![1] };
        assert_eq!(Local::decode(&c.encode()).unwrap(), c);
        assert_eq!(run_hash("run-001"), 0x064f_94e3_fb89_7ff4);
        assert_eq!(run_hash(""), 0xcbf29ce484222325);
    }
}
