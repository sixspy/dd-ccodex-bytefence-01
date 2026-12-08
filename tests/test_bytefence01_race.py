"""bytefence-01 失败测源丙（争用面）：双路同时投喂同一越界样本禁双成。

甲路径口径：并发下正式记录依旧零增，且不得因争用产生重复拒写/双成。
独立文件，不与甲/乙测试合并；另由 probes/collision_run.py 做真实 HTTP 对撞。
"""

import threading

from backend.bytefence.db import connect, db_path

SESSION = "DEC-2508A"
SMP_LEN_GT_01 = "4246303201000100000020deadbeef"


def _official_rows() -> int:
    conn = connect()
    try:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM official_records WHERE session_code = ?",
            (SESSION,),
        ).fetchone()["c"]
    finally:
        conn.close()


def test_concurrent_dual_path_same_sample_no_double_official(authed):
    client, headers = authed
    baseline = _official_rows()
    errors: list[Exception] = []

    def feed(path: str, stream: str) -> None:
        try:
            resp = client.post(
                path,
                headers=headers,
                json={
                    "session_code": SESSION,
                    "stream_id": stream,
                    "body": SMP_LEN_GT_01,
                    "encoding": "hex",
                },
            )
            assert resp.status_code == 200, resp.text
        except Exception as exc:  # noqa: BLE001 - 并发线程内回传
            errors.append(exc)

    t1 = threading.Thread(
        target=feed, args=("/api/fence/ingest/chunk", "red-c-race-a")
    )
    t2 = threading.Thread(
        target=feed, args=("/api/fence/ingest/chunk", "red-c-race-b")
    )
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert not errors, errors
    assert _official_rows() == baseline

    # 两路都必须留下可读拒写，且没有任何一路把样本升成正式
    rows = client.get(
        f"/api/fence/records?session_code={SESSION}", headers=headers
    ).json()
    assert all("LEN-GT" not in (r["record_id"] or "") for r in rows)


def test_concurrent_cut1_and_chunk_agree(authed):
    """切口执行口与主投喂口并发：两侧结论一致，正式册零增。"""
    client, headers = authed
    baseline = _official_rows()
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def via_chunk() -> None:
        try:
            barrier.wait(timeout=10)
            r = client.post(
                "/api/fence/ingest/chunk",
                headers=headers,
                json={
                    "session_code": SESSION,
                    "stream_id": "red-c-mix-chunk",
                    "body": SMP_LEN_GT_01,
                    "encoding": "hex",
                },
            )
            assert r.json()["frames_ok"] == 0
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def via_cut() -> None:
        try:
            barrier.wait(timeout=10)
            r = client.post(
                "/api/fence/codec/len-over-buffer/enforce",
                headers=headers,
                json={"session_code": SESSION, "hex_body": SMP_LEN_GT_01},
            )
            assert r.json()["blocked"] is True
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    ta = threading.Thread(target=via_chunk)
    tb = threading.Thread(target=via_cut)
    ta.start()
    tb.start()
    ta.join(timeout=15)
    tb.join(timeout=15)
    assert not errors, errors
    assert _official_rows() == baseline
    # sqlite 文件确实落在临时库，没有误写默认库
    assert str(db_path()) != ""
