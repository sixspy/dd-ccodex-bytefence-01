from backend.bytefence.cut_registry import MODULES, all_cuts


def test_fifteen_cuts_registered():
    book = all_cuts()
    assert len(book) == 15
    assert [item["cut"] for item in book] == list(range(1, 16))


def test_each_cut_pending(authed):
    client, headers = authed
    for mod in MODULES:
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
        if mod.CUT_NO == 1:
            # 切口 1 已按甲路径落地：该样本未越界时放行但绝不代写，不再是 pending 空桩
            assert data.get("pending") is False
            assert data.get("wrote") is False
            assert data.get("blocked") is False
        else:
            assert data.get("pending") is True
            assert data.get("wrote") is False


def test_cut1_blocks_len_lie_fixture(authed):
    """切口 1 对长度谎称夹具的阻断口径（与 bytefence-01 三组测源分开维护）。"""
    client, headers = authed
    lie = "4246303201000100000020deadbeef"
    response = client.post(
        "/api/fence/codec/len-over-buffer/enforce",
        headers=headers,
        json={"session_code": "DEC-2508A", "hex_body": lie},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["pending"] is False and data["blocked"] is True and data["wrote"] is False
    assert data["reason"] == "声明长度超出缓冲"