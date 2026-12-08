from backend.bytefence.cut_registry import MODULES, all_cuts
from backend.bytefence.codec.frame import encode_payload_record


def test_fifteen_cuts_registered():
    book = all_cuts()
    assert len(book) == 15
    assert [item["cut"] for item in book] == list(range(1, 16))


def test_each_cut_pending(authed):
    client, headers = authed
    for mod in MODULES:
        if mod.CUT_NO == 1:
            # 切口 1 已落地执法，不再是空桩，其专项行为见 test_len_over_buffer_*
            continue
        if mod.CUT_NO == 15:
            response = client.post(mod.PATH, headers=headers, json={})
        elif mod.CUT_NO == 10:
            response = client.post(mod.PATH, headers=headers, json={"session_code": "DEC-2508A"})
        elif mod.CUT_NO == 14:
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "last_block": 2},
            )
        elif mod.CUT_NO in (12, 13):
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "stream_id": "cut-test"},
            )
        elif mod.CUT_NO == 2:
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "hex_body": "42414430"},
            )
        else:
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "hex_body": "424630320100"},
            )
        assert response.status_code == 200, mod.PATH
        data = response.json()
        assert data.get("pending") is True
        assert data.get("wrote") is False


def test_cut1_enforce_len_lie_zero_official_and_trace(authed):
    """甲路径：长度越界正式册零增，拒解日志与隔离草稿双留痕。"""
    client, headers = authed
    sample = "4246303201000100000100cafe"  # SMP-LEN-GT-01：声明 256，实余 2

    before = len(client.get("/api/fence/records?session_code=DEC-2508A", headers=headers).json())
    drafts_before = client.get("/api/fence/isolated?session_code=DEC-2508A", headers=headers).json()

    resp = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": "DEC-2508A", "hex_body": sample},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["pending"] is False
    assert data["decision"] == "rejected"
    assert data["reason"] == "声明长度超出缓冲"
    assert data["wrote"] is False
    assert data["official_ids"] == []
    assert data["official_delta"] == 0
    assert data["observation"]["overflow"]["declared_len"] == 256
    assert data["observation"]["overflow"]["remaining_bytes"] == 2

    # 正式记录册零增
    after = client.get("/api/fence/records?session_code=DEC-2508A", headers=headers).json()
    assert len(after) == before

    # 隔离草稿台非空且新增一条长度谎称痕迹
    drafts_after = client.get("/api/fence/isolated?session_code=DEC-2508A", headers=headers).json()
    assert len(drafts_after) == len(drafts_before) + 1
    assert drafts_after[0]["reason"] == "声明长度超出缓冲"

    # 齐套看板不得因拒解翻绿
    perf = client.get("/api/fence/perf/snapshot", headers=headers).json()
    assert perf["budget_green"] is False


def test_cut1_valid_frame_not_written_by_cut(authed):
    """合法帧走主链路；切口 1 端点只读判定，绝不替它写正式册。"""
    client, headers = authed
    good = encode_payload_record("REC-CUT1-GUARD", "切口1不写合法帧", "x").hex()
    before = len(client.get("/api/fence/records?session_code=DEC-2508A", headers=headers).json())
    resp = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": "DEC-2508A", "hex_body": good},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["decision"] == "not_len_lie"
    assert data["wrote"] is False
    after = client.get("/api/fence/records?session_code=DEC-2508A", headers=headers).json()
    assert len(after) == before


def test_cut1_repeat_feed_dedupes(authed):
    """同样本重复/并发投喂：零双成，隔离草稿不重复插入。"""
    client, headers = authed
    sample = "4246303201000100000100cafe"
    before = len(client.get("/api/fence/records?session_code=DEC-2508A", headers=headers).json())
    drafts_before = len(client.get("/api/fence/isolated?session_code=DEC-2508A", headers=headers).json())

    first = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": "DEC-2508A", "hex_body": sample},
    ).json()
    second = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": "DEC-2508A", "hex_body": sample},
    ).json()

    assert first["official_delta"] == 0 and second["official_delta"] == 0
    assert first["isolated_id"] == second["isolated_id"]
    records = client.get("/api/fence/records?session_code=DEC-2508A", headers=headers).json()
    drafts = client.get("/api/fence/isolated?session_code=DEC-2508A", headers=headers).json()
    assert len(records) == before
    assert len(drafts) == drafts_before + 1
