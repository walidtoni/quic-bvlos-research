from tb import mavlite as mv


def test_crc_reference():
    crc = 0xFFFF
    for b in b"123456789":
        crc = mv.crc_accumulate(b, crc)
    assert crc == 0x6F91


def test_pack_parse_ack_and_truncation():
    f = mv.pack(1, 1, 1, mv.MSG_COMMAND_ACK, mv.command_ack(50123, 3, 0, 0))
    assert f[1] == 3  # payload dipangkas (nol di ujung)
    (g,) = mv.Parser().feed(f)
    assert g.ack()["command"] == 50123 and g.ack()["result"] == 3


def test_stream_parser_skips_garbage_and_v1():
    v1 = bytes([0xFE, 2, 0, 1, 1, 0, 9, 9, 0, 0])
    f = mv.pack(2, 255, 190, mv.MSG_COMMAND_LONG, mv.command_long(50000, 1, 1))
    p = mv.Parser()
    out = p.feed(b"\x00\x13" + v1 + f[:5]) + p.feed(f[5:])
    assert len(out) == 1 and out[0].command_long()["command"] == 50000
