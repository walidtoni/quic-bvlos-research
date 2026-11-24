//! MAVLink 2 minimal: hanya pesan yang dipakai testbed.
//!
//! | Pesan                | msgid | CRC_EXTRA | panjang payload penuh |
//! |----------------------|-------|-----------|-----------------------|
//! | HEARTBEAT            | 0     | 50        | 9                     |
//! | GLOBAL_POSITION_INT  | 33    | 104       | 28                    |
//! | COMMAND_LONG         | 76    | 152       | 33                    |
//! | COMMAND_ACK          | 77    | 143       | 10                    |
//!
//! Frame tidak ditandatangani (Batasan 1.3: MAVLink lokal tanpa signature).

pub const STX_V2: u8 = 0xFD;
pub const STX_V1: u8 = 0xFE;

pub const MSG_HEARTBEAT: u32 = 0;
pub const MSG_GLOBAL_POSITION_INT: u32 = 33;
pub const MSG_COMMAND_LONG: u32 = 76;
pub const MSG_COMMAND_ACK: u32 = 77;

pub const MAV_RESULT_ACCEPTED: u8 = 0;
pub const MAV_RESULT_UNSUPPORTED: u8 = 3;

pub fn crc_extra(msgid: u32) -> Option<u8> {
    match msgid {
        MSG_HEARTBEAT => Some(50),
        MSG_GLOBAL_POSITION_INT => Some(104),
        MSG_COMMAND_LONG => Some(152),
        MSG_COMMAND_ACK => Some(143),
        _ => None,
    }
}

/// CRC-16/MCRF4XX (X.25) sebagaimana dipakai MAVLink.
pub fn crc_accumulate(byte: u8, crc: u16) -> u16 {
    let mut tmp = byte ^ (crc & 0xFF) as u8;
    tmp ^= tmp << 4;
    let t = tmp as u16;
    (crc >> 8) ^ (t << 8) ^ (t << 3) ^ (t >> 4)
}

pub fn crc_calc(bytes: &[u8], extra: u8) -> u16 {
    let mut crc: u16 = 0xFFFF;
    for b in bytes {
        crc = crc_accumulate(*b, crc);
    }
    crc_accumulate(extra, crc)
}

/// Membentuk frame MAVLink 2 (dengan pemangkasan nol di ujung payload).
pub fn pack_v2(seq: u8, sysid: u8, compid: u8, msgid: u32, payload: &[u8]) -> Vec<u8> {
    let extra = crc_extra(msgid).expect("msgid tidak didukung testbed");
    let mut len = payload.len();
    while len > 1 && payload[len - 1] == 0 {
        len -= 1;
    }
    let mut f = Vec::with_capacity(12 + len);
    f.push(STX_V2);
    f.push(len as u8);
    f.push(0); // incompat_flags (tanpa signature)
    f.push(0); // compat_flags
    f.push(seq);
    f.push(sysid);
    f.push(compid);
    f.push((msgid & 0xFF) as u8);
    f.push(((msgid >> 8) & 0xFF) as u8);
    f.push(((msgid >> 16) & 0xFF) as u8);
    f.extend_from_slice(&payload[..len]);
    let crc = crc_calc(&f[1..], extra);
    f.extend_from_slice(&crc.to_le_bytes());
    f
}

/// Payload COMMAND_LONG (urutan wire: 7×float, command, target_system,
/// target_component, confirmation).
pub fn command_long_payload(command: u16, target_sys: u8, target_comp: u8, params: [f32; 7]) -> Vec<u8> {
    let mut p = Vec::with_capacity(33);
    for v in params {
        p.extend_from_slice(&v.to_le_bytes());
    }
    p.extend_from_slice(&command.to_le_bytes());
    p.push(target_sys);
    p.push(target_comp);
    p.push(0);
    p
}

pub fn heartbeat_payload_gcs() -> Vec<u8> {
    // custom_mode=0, type=MAV_TYPE_GCS(6), autopilot=MAV_AUTOPILOT_INVALID(8),
    // base_mode=0, system_status=MAV_STATE_ACTIVE(4), mavlink_version=3
    let mut p = vec![0u8; 4];
    p.extend_from_slice(&[6, 8, 0, 4, 3]);
    p
}

#[derive(Debug, Clone, PartialEq)]
pub struct Frame {
    pub seq: u8,
    pub sysid: u8,
    pub compid: u8,
    pub msgid: u32,
    /// Payload yang sudah dipulihkan ke panjang penuh (nol di ujung diisi).
    pub payload: Vec<u8>,
}

fn full_len(msgid: u32) -> usize {
    match msgid {
        MSG_HEARTBEAT => 9,
        MSG_GLOBAL_POSITION_INT => 28,
        MSG_COMMAND_LONG => 33,
        MSG_COMMAND_ACK => 10,
        _ => 0,
    }
}

/// Mengurai satu frame MAVLink 2 lengkap. Mengembalikan `None` bila CRC salah
/// atau pesan tidak dikenal.
pub fn parse_v2(buf: &[u8]) -> Option<Frame> {
    if buf.len() < 12 || buf[0] != STX_V2 {
        return None;
    }
    let len = buf[1] as usize;
    let incompat = buf[2];
    let sig = if incompat & 0x01 != 0 { 13 } else { 0 };
    let total = 10 + len + 2 + sig;
    if buf.len() < total {
        return None;
    }
    let msgid = buf[7] as u32 | (buf[8] as u32) << 8 | (buf[9] as u32) << 16;
    let extra = crc_extra(msgid)?;
    let crc = u16::from_le_bytes([buf[10 + len], buf[11 + len]]);
    if crc_calc(&buf[1..10 + len], extra) != crc {
        return None;
    }
    let mut payload = buf[10..10 + len].to_vec();
    let fl = full_len(msgid);
    if payload.len() < fl {
        payload.resize(fl, 0);
    }
    Some(Frame { seq: buf[4], sysid: buf[5], compid: buf[6], msgid, payload })
}

/// Field COMMAND_ACK yang dipakai untuk korelasi transaksi.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CommandAck {
    pub command: u16,
    pub result: u8,
    pub target_system: u8,
    pub target_component: u8,
}

pub fn decode_command_ack(f: &Frame) -> Option<CommandAck> {
    if f.msgid != MSG_COMMAND_ACK || f.payload.len() < 10 {
        return None;
    }
    let p = &f.payload;
    Some(CommandAck {
        command: u16::from_le_bytes([p[0], p[1]]),
        result: p[2],
        target_system: p[8],
        target_component: p[9],
    })
}

pub fn command_ack_payload(command: u16, result: u8, target_sys: u8, target_comp: u8) -> Vec<u8> {
    let mut p = Vec::with_capacity(10);
    p.extend_from_slice(&command.to_le_bytes());
    p.push(result);
    p.push(0); // progress
    p.extend_from_slice(&0i32.to_le_bytes()); // result_param2
    p.push(target_sys);
    p.push(target_comp);
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crc_reference_vector() {
        // Vektor uji CRC-16/MCRF4XX untuk "123456789" adalah 0x6F91.
        let mut crc = 0xFFFFu16;
        for b in b"123456789" {
            crc = crc_accumulate(*b, crc);
        }
        assert_eq!(crc, 0x6F91);
    }

    #[test]
    fn command_long_roundtrip() {
        let p = command_long_payload(50123, 1, 1, [0.0; 7]);
        assert_eq!(p.len(), 33);
        let f = pack_v2(7, 255, 190, MSG_COMMAND_LONG, &p);
        let g = parse_v2(&f).expect("parse");
        assert_eq!(g.msgid, MSG_COMMAND_LONG);
        assert_eq!(g.sysid, 255);
        assert_eq!(g.payload, p);
        assert_eq!(u16::from_le_bytes([g.payload[28], g.payload[29]]), 50123);
    }

    #[test]
    fn ack_roundtrip_and_truncation() {
        let p = command_ack_payload(50123, MAV_RESULT_UNSUPPORTED, 255, 190);
        let f = pack_v2(1, 1, 1, MSG_COMMAND_ACK, &p);
        let g = parse_v2(&f).unwrap();
        let a = decode_command_ack(&g).unwrap();
        assert_eq!(a.command, 50123);
        assert_eq!(a.result, 3);
        assert_eq!(a.target_system, 255);
        // tanpa target: nol di ujung dipangkas lalu dipulihkan
        let p2 = command_ack_payload(50123, 3, 0, 0);
        let f2 = pack_v2(2, 1, 1, MSG_COMMAND_ACK, &p2);
        assert_eq!(f2[1], 3, "payload dipangkas menjadi 3 byte");
        let a2 = decode_command_ack(&parse_v2(&f2).unwrap()).unwrap();
        assert_eq!(a2.command, 50123);
    }

    #[test]
    fn corrupted_crc_rejected() {
        let mut f = pack_v2(0, 255, 190, MSG_HEARTBEAT, &heartbeat_payload_gcs());
        let n = f.len();
        f[n - 1] ^= 0xFF;
        assert!(parse_v2(&f).is_none());
    }
}
