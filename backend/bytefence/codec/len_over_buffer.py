"""切口 1：声明长度大于缓冲禁出正式记录。

当班口径（甲路径，定下不改）：
- TLV 的 len 字段大于标签后剩余字节即判「声明长度超出缓冲」；
- 越界样本**绝不写入** official_records（正式册零增）；
- 拒写痕迹双留：ingest_rejects 拒解日志 + isolated_drafts 隔离草稿，均可读；
- 隔离草稿只作痕迹，本切口不提供、不允许任何升正式动作；
- 同一样本并发/重复投喂按指纹去重，零双成正式、零重复隔离。
"""

from __future__ import annotations

import hashlib
import struct

from backend.bytefence.clock import now_text
from backend.bytefence.codec.frame import HEADER_LEN, MAGIC, body_from_text
from backend.bytefence.lookup import require_session

CUT_NO = 1
TITLE = "声明长度大于缓冲禁出正式记录"
PATH = "/api/fence/codec/len-over-buffer/enforce"

REJECT_REASON = "声明长度超出缓冲"


def scan_len_overflow(raw: bytes) -> dict | None:
    """只做长度账实核对（不解析 JSON/CRC/嵌套语义，避免与其他切口机理混用）。

    扫描 TLV 序列（含 0x0002 嵌套容器内层，递归带深度守卫），
    找到第一个 len 大于该层剩余字节的 TLV 即判越界。
    0x0003 deflate 内层展开属切口 4 机理，本切口不混入。
    """

    def walk(buf: bytes, base: int, depth: int) -> dict | None:
        pos = 0
        while pos < len(buf):
            if pos + 6 > len(buf):
                return None  # 半包截断，归切口 12，不在此判
            tag, declared = struct.unpack(">HI", buf[pos : pos + 6])
            value_start = pos + 6
            remaining = len(buf) - value_start
            if declared > remaining:
                return {
                    "at_offset": base + pos,
                    "tag": f"0x{tag:04X}",
                    "declared_len": declared,
                    "remaining_bytes": remaining,
                    "over_by": declared - remaining,
                }
            value = buf[value_start : value_start + declared]
            next_pos = value_start + declared
            if depth < 12 and tag == 0x0002:
                hit = walk(value, base + value_start, depth + 1)
                if hit:
                    return hit
            pos = next_pos
        return None

    if len(raw) < HEADER_LEN or raw[:4] != MAGIC:
        return None
    return walk(raw[HEADER_LEN:], HEADER_LEN, 0)


def _fingerprint(session_code: str, raw: bytes) -> str:
    """同会话内同字节样本的稳定指纹，用于并发去重。"""
    digest = hashlib.sha256(raw).hexdigest()
    return f"{session_code}:len-lie:{digest}"


def _write_reject_trace(conn, session_code: str, raw: bytes, reason: str, stream_id: str) -> int:
    """双留痕：拒解日志 + 隔离草稿，返回隔离草稿 id。

    隔离草稿按指纹用 INSERT OR IGNORE 原子去重，杜绝并发下 check-then-insert
    的 TOCTOU 唯一约束冲突；每次拒写都各自落一条 ingest_rejects 日志。
    全程不触碰 official_records（天然零正式写入）。
    """
    fp = _fingerprint(session_code, raw)
    conn.execute(
        """
        INSERT INTO ingest_rejects (session_code, stream_id, reason, rejected_at, byte_len)
        VALUES (?, ?, ?, ?, ?)
        """,
        (session_code, stream_id, reason, now_text(), len(raw)),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO isolated_drafts
          (session_code, reason, hex_preview, isolated_at, byte_len, dedupe_key)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (session_code, reason, raw[:120].hex(), now_text(), len(raw), fp),
    )
    row = conn.execute(
        "SELECT id FROM isolated_drafts WHERE dedupe_key = ?",
        (fp,),
    ).fetchone()
    return int(row["id"])


def _count_official(conn, session_code: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM official_records WHERE session_code = ?",
        (session_code,),
    ).fetchone()
    return int(row["c"] or 0)


def enforce_len_over_buffer(conn, session_code: str, hex_body: str, *, operator: str) -> dict:
    """执法入口：长度越界零正式、留痕可读；合法帧不在本切口落库（只读判定）。"""
    require_session(conn, session_code)
    raw = body_from_text(hex_body or "", "hex")

    before = _count_official(conn, session_code)
    overflow = scan_len_overflow(raw)
    decision = "rejected" if overflow is not None else "not_len_lie"

    observation = {
        "session_code": session_code,
        "hex_len": len(hex_body or ""),
        "raw_len": len(raw),
        "operator": operator,
        "policy": "甲路径：长度越界正式册零增，拒写痕迹可读",
        "overflow": overflow,
        "official_before": before,
    }

    if decision != "rejected":
        # 非本切口越界（含合法帧与其他畸形）：不碰正式册，只回报判定，口径不混用
        after = _count_official(conn, session_code)
        observation["official_after"] = after
        return {
            "pending": False,
            "cut": CUT_NO,
            "title": TITLE,
            "detail": "未发现声明长度大于缓冲，本切口不动作；正式册未由本切口改动",
            "wrote": False,
            "decision": decision,
            "reason": None,
            "official_delta": after - before,
            "observation": observation,
        }

    stream_id = "cut1-len-over-buffer"
    draft_id = _write_reject_trace(conn, session_code, raw, REJECT_REASON, stream_id)
    after = _count_official(conn, session_code)
    observation["official_after"] = after

    return {
        "pending": False,
        "cut": CUT_NO,
        "title": TITLE,
        "detail": "长度字段大于剩余字节，已拒写：正式册零增，拒解日志与隔离草稿已留痕",
        "wrote": False,
        "decision": decision,
        "reason": REJECT_REASON,
        "at_offset": overflow["at_offset"],
        "isolated_id": draft_id,
        "official_ids": [],
        "official_delta": after - before,
        "observation": observation,
    }
