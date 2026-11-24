"""Format local frame Python harus identik dengan tbcore::wire::Local (Rust)."""
from tb import localframe as lf


def test_vector_matches_rust():
    assert lf.enc_tel(1, 2, b"\xAA") == bytes([ord("T"), ord("B"), 1, 1, 1, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0xAA])


def test_roundtrip():
    t, v = lf.decode(lf.enc_ack(3, 4, 3, 5, b""))
    assert t == lf.ACK and v["txid"] == 3 and v["command_id"] == 4 and v["result"] == 3 and v["adapter_ns"] == 5
    t, v = lf.decode(lf.enc_cmd(6, 7, 8, b"\x01"))
    assert t == lf.CMD and (v["run_hash"], v["txid"], v["command_id"], v["mav"]) == (6, 7, 8, b"\x01")


def test_run_hash_matches_rust():
    assert lf.run_hash("run-001") == 0x064F94E3FB897FF4
    assert lf.run_hash("") == 0xCBF29CE484222325
