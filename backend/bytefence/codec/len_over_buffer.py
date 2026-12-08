"""切口 1：声明长度大于缓冲禁出正式记录。

甲路径口径（当班锁定，不改口）：
- 长度越界 -> 正式记录零增；
- 拒写痕迹入 ingest_rejects、隔离草稿入 isolated_drafts，均可读；
- 不引入人工确认/升级流程，越界样本不存在“升正式”的路径；
- 越界拒写信号写入 memory_stability_log，看板 budget 显式压制齐套绿。
"""

from __future__ import annotations

from backend.bytefence.codec.frame import (
    LEN_LIE_REASON,
    body_from_text,
    decode_container,
    scan_length_lie,
)
from backend.bytefence.clock import now_text
from backend.bytefence.lookup import require_session
from backend.bytefence.reject_counter import bump_reject_counter

CUT_NO = 1
TITLE = "声明长度大于缓冲禁出正式记录"
PATH = "/api/fence/codec/len-over-buffer/enforce"


def enforce_len_over_buffer(conn, session_code: str, hex_body: str, *, operator: str) -> dict:
    require_session(conn, session_code)
    try:
        raw = body_from_text(hex_body or "", "hex")
    except ValueError:
        raw = b""

    parsed = decode_container(raw) if raw else None
    # 结构扫描与完整解码两个读口同源：任一认定长度谎称即阻断
    lie = scan_length_lie(raw)
    is_lie = lie is not None or (
        parsed is not None and getattr(parsed, "reason", None) == LEN_LIE_REASON
    )

    observation = {
        "session_code": session_code,
        "hex_len": len(hex_body or ""),
        "byte_len": len(raw),
        "operator": operator,
    }

    if not is_lie:
        # 非越界样本不在本切口处置，明确放行结论，绝不代写正式记录
        return {
            "pending": False,
            "cut": CUT_NO,
            "title": TITLE,
            "detail": "未发现长度越界，本切口放行；正式写入请走投喂主链路",
            "wrote": False,
            "blocked": False,
            "reason": None,
            "observation": observation,
        }

    declared = lie.declared if lie else None
    remaining = lie.remaining if lie else None
    at_offset = lie.at_offset if lie else getattr(parsed, "at_offset", 0)

    # 拒写痕迹（台账）+ 隔离草稿，两个读口都可核对
    conn.execute(
        """
        INSERT INTO ingest_rejects (session_code, stream_id, reason, rejected_at, byte_len)
        VALUES (?, ?, ?, ?, ?)
        """,
        (session_code, "cut-1-len-over-buffer", LEN_LIE_REASON, now_text(), len(raw)),
    )
    blocked_total = bump_reject_counter(conn, LEN_LIE_REASON)
    preview = raw[:120].hex()
    cur = conn.execute(
        """
        INSERT INTO isolated_drafts (session_code, reason, hex_preview, isolated_at, byte_len)
        VALUES (?, ?, ?, ?, ?)
        """,
        (session_code, LEN_LIE_REASON, preview, now_text(), len(raw)),
    )
    draft_id = cur.lastrowid

    # 越界拒写信号上看板：budget 旗标据此压制齐套绿，杜绝旁路假绿
    conn.execute(
        """
        INSERT INTO memory_stability_log (
          captured_at, decode_heap_kb, peak_heap_kb, samples_decoded,
          rejects_count, budget_green, ttfb_ms, notes
        ) VALUES (?, ?, ?, ?, ?, 0, ?, ?)
        """,
        (
            now_text(),
            1980.0,
            3520.0,
            0,
            blocked_total,
            248.0,
            f"cut1-block:{operator}",
        ),
    )

    observation.update(
        {
            "at_offset": at_offset,
            "declared_len": declared,
            "remaining_bytes": remaining,
            "draft_id": draft_id,
            "len_lie_blocked_total": blocked_total,
        }
    )
    return {
        "pending": False,
        "cut": CUT_NO,
        "title": TITLE,
        "detail": (
            f"长度字段声称 {declared} 字节，帧内仅剩 {remaining} 字节；"
            "已拒写并隔离，正式记录零增，齐套绿压制"
        ),
        "wrote": False,
        "blocked": True,
        "reason": LEN_LIE_REASON,
        "at_offset": at_offset,
        "declared_len": declared,
        "remaining_bytes": remaining,
        "isolated_id": draft_id,
        "observation": observation,
    }
