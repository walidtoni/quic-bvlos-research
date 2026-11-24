"""MAVLink 2 minimal tanpa dependensi (setara `tbcore::mavlink`).

Dipakai adapter, stub SITL, dan verifikasi ID probe. Untuk ArduPilot SITL
sungguhan, pengurai ini cukup karena adapter hanya perlu: HEARTBEAT (0),
GLOBAL_POSITION_INT (33), COMMAND_LONG (76), COMMAND_ACK (77). Frame lain
dilewati berdasarkan panjangnya (CRC tidak diperiksa untuk msgid tak dikenal).
"""
import struct

STX2, STX1 = 0xFD, 0xFE
CRC_EXTRA = {0: 50, 33: 104, 76: 152, 77: 143}
FULL_LEN = {0: 9, 33: 28, 76: 33, 77: 10}
MSG_HEARTBEAT, MSG_GPI, MSG_COMMAND_LONG, MSG_COMMAND_ACK = 0, 33, 76, 77
MAV_CMD_SET_MESSAGE_INTERVAL = 511
MAV_RESULT_ACCEPTED, MAV_RESULT_UNSUPPORTED = 0, 3


def crc_accumulate(b: int, crc: int) -> int:
    tmp = (b ^ (crc & 0xFF)) & 0xFF
    tmp = (tmp ^ (tmp << 4)) & 0xFF
    return ((crc >> 8) ^ (tmp << 8) ^ (tmp << 3) ^ (tmp >> 4)) & 0xFFFF


def crc_calc(data: bytes, extra: int) -> int:
    crc = 0xFFFF
    for b in data:
        crc = crc_accumulate(b, crc)
    return crc_accumulate(extra, crc)


def pack(seq: int, sysid: int, compid: int, msgid: int, payload: bytes) -> bytes:
    n = len(payload)
    while n > 1 and payload[n - 1] == 0:
        n -= 1
    hdr = bytes([n, 0, 0, seq & 0xFF, sysid, compid, msgid & 0xFF, (msgid >> 8) & 0xFF, (msgid >> 16) & 0xFF])
    body = hdr + payload[:n]
    return bytes([STX2]) + body + struct.pack("<H", crc_calc(body, CRC_EXTRA[msgid]))


def command_long(command: int, tsys: int, tcomp: int, params=(0.0,) * 7) -> bytes:
    return struct.pack("<7fHBBB", *params, command, tsys, tcomp, 0)


def command_ack(command: int, result: int, tsys: int, tcomp: int) -> bytes:
    return struct.pack("<HBBiBB", command, result, 0, 0, tsys, tcomp)


def heartbeat(mav_type=1, autopilot=3, base_mode=0, custom_mode=0, status=4) -> bytes:
    return struct.pack("<IBBBBB", custom_mode, mav_type, autopilot, base_mode, status, 3)


def global_position_int(time_boot_ms, lat_e7, lon_e7, alt_mm, rel_alt_mm, vx=0, vy=0, vz=0, hdg=0) -> bytes:
    return struct.pack("<IiiiihhhH", time_boot_ms, lat_e7, lon_e7, alt_mm, rel_alt_mm, vx, vy, vz, hdg)


class Frame:
    __slots__ = ("raw", "seq", "sysid", "compid", "msgid", "payload")

    def __init__(self, raw, seq, sysid, compid, msgid, payload):
        self.raw, self.seq, self.sysid, self.compid, self.msgid, self.payload = raw, seq, sysid, compid, msgid, payload

    def ack(self):
        p = self.payload
        cmd, res, _prog, _rp2, ts, tc = struct.unpack_from("<HBBiBB", p)
        return {"command": cmd, "result": res, "target_system": ts, "target_component": tc}

    def command_long(self):
        v = struct.unpack_from("<7fHBBB", self.payload)
        return {"command": v[7], "target_system": v[8], "target_component": v[9], "params": v[:7]}

    def heartbeat(self):
        cm, typ, ap, bm, st, _ = struct.unpack_from("<IBBBBB", self.payload)
        return {"custom_mode": cm, "type": typ, "autopilot": ap, "base_mode": bm, "system_status": st}


class Parser:
    """Pengurai aliran byte (TCP/serial) menjadi Frame."""

    def __init__(self):
        self.buf = bytearray()
        self.crc_errors = 0

    def feed(self, data: bytes):
        self.buf += data
        out = []
        while True:
            i = next((k for k, b in enumerate(self.buf) if b in (STX1, STX2)), None)
            if i is None:
                self.buf.clear()
                return out
            if i:
                del self.buf[:i]
            if self.buf[0] == STX1:  # MAVLink 1: lewati
                if len(self.buf) < 8:
                    return out
                total = 6 + self.buf[1] + 2
                if len(self.buf) < total:
                    return out
                del self.buf[:total]
                continue
            if len(self.buf) < 12:
                return out
            n = self.buf[1]
            sig = 13 if self.buf[2] & 1 else 0
            total = 10 + n + 2 + sig
            if len(self.buf) < total:
                return out
            raw = bytes(self.buf[:total])
            del self.buf[:total]
            msgid = raw[7] | raw[8] << 8 | raw[9] << 16
            if msgid in CRC_EXTRA:
                crc = struct.unpack_from("<H", raw, 10 + n)[0]
                if crc_calc(raw[1 : 10 + n], CRC_EXTRA[msgid]) != crc:
                    self.crc_errors += 1
                    continue
                payload = raw[10 : 10 + n] + bytes(max(0, FULL_LEN[msgid] - n))
            else:
                payload = raw[10 : 10 + n]
            out.append(Frame(raw, raw[4], raw[5], raw[6], msgid, payload))
