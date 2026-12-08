"""拒写原因的轻量累计计数（O(1) 读，避免随拒收表增长的全表 COUNT）。"""

from __future__ import annotations


def bump_reject_counter(conn, reason: str, step: int = 1) -> int:
    """原子累加某拒写原因的计数，返回累加后总数。"""
    conn.execute(
        """
        INSERT INTO reject_counters (reason, total) VALUES (?, ?)
        ON CONFLICT(reason) DO UPDATE SET total = total + excluded.total
        """,
        (reason, step),
    )
    row = conn.execute(
        "SELECT total FROM reject_counters WHERE reason = ?", (reason,)
    ).fetchone()
    return int(row["total"] or 0)


def read_reject_counter(conn, reason: str) -> int:
    row = conn.execute(
        "SELECT total FROM reject_counters WHERE reason = ?", (reason,)
    ).fetchone()
    return int(row["total"] or 0) if row else 0
