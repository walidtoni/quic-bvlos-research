"""Format *local frame* adapter PC ⇄ companion Pi (identik dengan
`tbcore::wire::Local`). Little-endian:

    b"TB" | type(u8) | ver(u8)=1 | body
    TEL(1): sample_no u32 | ingress_ns u64 | mavlink
    ACK(2): txid u64 | command_id u16 | result u8 | adapter_ns u64 | mavlink
    CMD(3): run_hash u64 | txid u64 | command_id u16 | mavlink
    HB(4) : mavlink
"""
import struct

MAGIC = b"TB"
VER = 1
TEL, ACK, CMD, HB = 1, 2, 3, 4


def run_hash(run_id: str) -> int:
    """FNV-1a 64-bit, sama dengan `tbcore::wire::run_hash`."""
    h = 0xCBF29CE484222325
    for b in run_id.encode():
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def enc_tel(sample_no: int, ingress_ns: int, mav: bytes) -> bytes:
    return MAGIC + bytes([TEL, VER]) + struct.pack("<IQ", sample_no, ingress_ns) + mav


def enc_ack(txid: int, command_id: int, result: int, adapter_ns: int, mav: bytes) -> bytes:
    return MAGIC + bytes([ACK, VER]) + struct.pack("<QHBQ", txid, command_id, result, adapter_ns) + mav


def enc_cmd(run_h: int, txid: int, command_id: int, mav: bytes) -> bytes:
    return MAGIC + bytes([CMD, VER]) + struct.pack("<QQH", run_h, txid, command_id) + mav


def enc_hb(mav: bytes) -> bytes:
    return MAGIC + bytes([HB, VER]) + mav


def decode(b: bytes):
    """Mengembalikan (type, dict) atau None."""
    if len(b) < 4 or b[:2] != MAGIC or b[3] != VER:
        return None
    t, body = b[2], b[4:]
    try:
        if t == TEL:
            s, ing = struct.unpack_from("<IQ", body)
            return TEL, {"sample_no": s, "ingress_ns": ing, "mav": body[12:]}
        if t == ACK:
            tx, c, r, an = struct.unpack_from("<QHBQ", body)
            return ACK, {"txid": tx, "command_id": c, "result": r, "adapter_ns": an, "mav": body[19:]}
        if t == CMD:
            rh, tx, c = struct.unpack_from("<QQH", body)
            return CMD, {"run_hash": rh, "txid": tx, "command_id": c, "mav": body[18:]}
        if t == HB:
            return HB, {"mav": body}
    except struct.error:
        return None
    return None
