"""bytefence-01 失败测源乙（旁路假绿面）：三面同源，越界不得亮齐套绿。

三张面：长度拒解面（拒写痕迹）/ 正式记录册 / 齐套看板。
甲路径下终态须同时满足：正式册零增、拒写痕迹可读、看板不得对越界给绿。
独立文件，不与甲/争用测试合并。
"""

SESSION = "DEC-2508A"
SMP_LEN_GT_01 = "4246303201000100000020deadbeef"
REASON = "声明长度超出缓冲"


def _summary(client, headers):
    return client.get(
        f"/api/fence/sessions/{SESSION}/summary", headers=headers
    ).json()


def test_len_lie_creates_readable_reject_trail(authed):
    """长度拒解面：越界必须在拒收台账留痕，不能只靠内存缓冲静默吃掉。"""
    client, headers = authed
    before = _summary(client, headers)
    resp = client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={
            "session_code": SESSION,
            "stream_id": "red-b-trail",
            "body": SMP_LEN_GT_01,
            "encoding": "hex",
        },
    )
    assert resp.status_code == 200
    after = _summary(client, headers)
    assert after["reject_count"] >= before["reject_count"] + 1
    assert any(r["reason"] == REASON for r in resp.json()["rejects"])


def test_three_faces_same_source_after_len_lie(authed):
    """终态三处读口同源：记录册 / 会话摘要 / 看板 official_total 必须一致。"""
    client, headers = authed
    client.post(
        "/api/fence/ingest/chunk",
        headers=headers,
        json={
            "session_code": SESSION,
            "stream_id": "red-b-three-face",
            "body": SMP_LEN_GT_01,
            "encoding": "hex",
        },
    )
    records = client.get(
        f"/api/fence/records?session_code={SESSION}", headers=headers
    ).json()
    summary = _summary(client, headers)
    perf = client.get("/api/fence/perf/snapshot", headers=headers).json()

    # 同一会话口径：记录册行数 == 摘要计数
    assert summary["official_count"] == len(records)
    # 全库口径：记录统计 == 看板 official_total
    stats = client.get("/api/fence/records/stats", headers=headers).json()
    assert stats["official_total"] == perf["official_total"]
    # 本会话本枚越界样本没有产生任何正式记录
    assert all(r["record_id"] != "SMP-LEN-GT-01" for r in records)


def test_budget_board_never_green_for_len_lie(authed):
    """齐套看板：存在越界拒写时，budget 旗标必须显式压制绿灯。"""
    client, headers = authed
    client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": SESSION, "hex_body": SMP_LEN_GT_01},
    )
    perf = client.get("/api/fence/perf/snapshot", headers=headers).json()
    budget = perf["budget"]
    # 越界拒绝信号必须在看板上有显式表达，不允许只给一个裸 green
    assert "len_lie_blocked" in budget
    assert budget["len_lie_blocked"] >= 1
    assert budget["all_ok"] is False
    assert budget["budget_green"] is False


def test_cut1_response_and_board_and_registry_agree(authed):
    """切口执行口的结论与看板、记录册三处一致，缺一处即假绿。"""
    client, headers = authed
    registry_before = len(
        client.get(f"/api/fence/records?session_code={SESSION}", headers=headers).json()
    )
    cut = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": SESSION, "hex_body": SMP_LEN_GT_01},
    ).json()
    registry_after = len(
        client.get(f"/api/fence/records?session_code={SESSION}", headers=headers).json()
    )
    perf = client.get("/api/fence/perf/snapshot", headers=headers).json()

    assert cut["blocked"] is True and cut["wrote"] is False
    assert registry_after == registry_before
    assert perf["budget"]["len_lie_blocked"] >= 1
    assert perf["budget"]["all_ok"] is False
