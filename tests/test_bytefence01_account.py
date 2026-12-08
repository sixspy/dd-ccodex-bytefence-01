"""bytefence-01 失败测源甲（写口账实面）：长度越界禁出正式记录。

口径：甲路径 —— 长度越界时正式记录必须零增，拒写痕迹可读。
与 test_bytefence01_green.py、test_bytefence01_race.py 互不合并，独立见红。
"""

import struct

import pytest

from backend.bytefence.codec.frame import (
    HEADER_LEN,
    MAGIC,
    encode_payload_record,
)

SESSION = "DEC-2508A"
# SMP-LEN-GT-01：BF02 v1 + tag 0x0001，len 声称 0x20，实际仅 4 字节 value
SMP_LEN_GT_01 = "4246303201000100000020deadbeef"
LIE_BYTES = bytes.fromhex(SMP_LEN_GT_01)


def _official_count(client, headers) -> int:
    rows = client.get(f"/api/fence/records?session_code={SESSION}", headers=headers).json()
    return len(rows)


def test_fixture_len_exceeds_remaining():
    # 夹具自检：声明确实大于缓冲余量，否则整组测试失去意义
    assert LIE_BYTES[:4] == MAGIC
    declared = int.from_bytes(LIE_BYTES[HEADER_LEN + 2 : HEADER_LEN + 6], "big")
    remaining = len(LIE_BYTES) - HEADER_LEN - 6
    assert declared == 32 and remaining == 4 and declared > remaining


def test_oneshot_len_lie_zero_official_growth(authed):
    client, headers = authed
    baseline = _official_count(client, headers)
    resp = client.post(
        "/api/fence/ingest/oneshot",
        headers=headers,
        json={"session_code": SESSION, "body": SMP_LEN_GT_01, "encoding": "hex"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["reason"] == "声明长度超出缓冲"
    assert body["official_ids"] == []
    assert _official_count(client, headers) == baseline


def test_chunked_len_lie_zero_official_growth(authed):
    """分两包追加后，长度谎称帧也不得静默滞留，更不得入册。"""
    client, headers = authed
    baseline = _official_count(client, headers)
    stream = "red-a-len-lie"
    cut = 16  # 8 字节处切，保证两包都是偶数位 hex；第一包仅含不完整 TLV 头
    assert SMP_LEN_GT_01[:cut] == "4246303201000100"
    r1 = client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={
            "session_code": SESSION,
            "stream_id": stream,
            "body": SMP_LEN_GT_01[:cut],
            "encoding": "hex",
        },
    )
    r2 = client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={
            "session_code": SESSION,
            "stream_id": stream,
            "body": SMP_LEN_GT_01[cut:],
            "encoding": "hex",
        },
    )
    assert r1.status_code == r2.status_code == 200
    merged = r2.json()
    assert merged["frames_ok"] == 0
    assert merged["official_ids"] == []
    assert _official_count(client, headers) == baseline
    # 甲路径的拒写痕迹必须可读：拒收台账有该原因
    rejects = [r["reason"] for r in merged["rejects"]]
    assert "声明长度超出缓冲" in rejects


def test_cut1_enforce_blocks_len_lie(authed):
    """切口 1 执行口：对越界样本必须返回阻断结论而非 pending 空桩。"""
    client, headers = authed
    baseline = _official_count(client, headers)
    resp = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": SESSION, "hex_body": SMP_LEN_GT_01},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("pending") is False
    assert data.get("wrote") is False
    assert data.get("blocked") is True
    assert data.get("reason") == "声明长度超出缓冲"
    assert _official_count(client, headers) == baseline


def test_valid_frame_still_writes_after_reject(authed):
    """拒写不得误伤合法帧：同流先谎称后合法，合法帧仍正常入册。"""
    client, headers = authed
    baseline = _official_count(client, headers)
    stream = "red-a-then-valid"
    client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={
            "session_code": SESSION,
            "stream_id": stream,
            "body": SMP_LEN_GT_01,
            "encoding": "hex",
        },
    )
    good = encode_payload_record("REC-RED-A", "合法补位", "谎称后仍应可写").hex()
    ok = client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={"session_code": SESSION, "stream_id": stream, "body": good, "encoding": "hex"},
    ).json()
    assert ok["frames_ok"] >= 1
    rows = client.get(f"/api/fence/records?session_code={SESSION}", headers=headers).json()
    assert any(r["record_id"] == "REC-RED-A" for r in rows)
    assert _official_count(client, headers) == baseline + 1


def test_nested_len_lie_also_blocked(authed):
    """嵌套容器内层的长度谎称同样不得静默滞留或入正式册。"""
    client, headers = authed
    baseline = _official_count(client, headers)
    inner = struct.pack(">HI", 0x0001, 100) + b"ab"  # 内层 len 谎称 100，实给 2
    nested = MAGIC + bytes([1]) + struct.pack(">HI", 0x0002, len(inner)) + inner
    resp = client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={
            "session_code": SESSION,
            "stream_id": "red-a-nested-lie",
            "body": nested.hex(),
            "encoding": "hex",
        },
    )
    body = resp.json()
    assert body["frames_ok"] == 0 and body["official_ids"] == []
    assert any(r["reason"] == "声明长度超出缓冲" for r in body["rejects"])
    assert body["buffer_len"] == 0  # 毒帧已清出缓冲，不再静默滞留
    assert _official_count(client, headers) == baseline


def test_scan_length_lie_unit():
    from backend.bytefence.codec.frame import scan_length_lie

    assert scan_length_lie(bytes.fromhex(SMP_LEN_GT_01)) is not None
    # 合法帧与真半包都不应误报
    good = encode_payload_record("REC-SCAN", "t", "b")
    assert scan_length_lie(good) is None
    assert scan_length_lie(good[:8]) is None  # 连 TLV 头都未齐
    assert scan_length_lie(b"XXXX") is None


def test_len_lie_with_full_header_but_shorter_stream(authed):
    """另造一枚长度谎称（与 SMP-LEN-GT-01 不同字节），防止只认固定夹具。"""
    client, headers = authed
    baseline = _official_count(client, headers)
    # tag 0x0101，len 声称 100，value 实给 2 字节
    lie = MAGIC + bytes([1]) + struct.pack(">HI", 0x0101, 100) + b"ab"
    resp = client.post(
        "/api/fence/ingest/oneshot",
        headers=headers,
        json={"session_code": SESSION, "body": lie.hex(), "encoding": "hex"},
    )
    assert resp.json()["ok"] is False
    assert _official_count(client, headers) == baseline
