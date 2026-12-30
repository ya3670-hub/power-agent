def test_get_power_status_filled():
    from mcp_server.server import get_power_status
    d = get_power_status()
    # 已填入查證資料：最新一筆是台電公開檔案最新日期 2026-11-30。
    assert d["records"], "power_daily.json 應已填入查證資料"
    latest = d["records"][0]
    assert latest["date"] == "2026-11-30"
    assert latest["reserve_rate_pct"] == 22.3
    assert latest["lamp"] == "綠燈"
    assert latest["reserve_萬瓩"] == 705.5


def test_get_power_status_by_date():
    from mcp_server.server import get_power_status
    d = get_power_status(date="2025-09-17")
    assert len(d["records"]) == 1
    assert d["records"][0]["reserve_rate_pct"] == 10.61
    assert "anomaly" in d["records"][0]


def test_get_power_trend_last_7():
    from mcp_server.server import get_power_trend
    d = get_power_trend(days=7)
    assert len(d["records"]) == 7
    assert d["records"][0]["date"] == "2026-11-24"
    assert d["records"][-1]["date"] == "2026-11-30"
    assert d["trend"]["min_rate_pct"] == 19.1
    assert d["trend"]["max_rate_pct"] == 30.2
    assert d["trend"]["all_green"] is True


# --- MCP client 路徑（agent/tools/registry.py）---

def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_default_tools_direct_when_no_mcp_url(monkeypatch):
    """MCP_URL 沒設：工具就是本機直接呼叫的函式，行為不變。"""
    from agent.tools import registry
    monkeypatch.delenv("MCP_URL", raising=False)
    tools = registry.default_tools()
    assert tools["get_power_status"] is registry.get_power_status
    assert tools["get_power_trend"] is registry.get_power_trend
    assert tools["decompose_change"] is registry.decompose_change
    assert tools["rank_unit_changes"] is registry.rank_unit_changes
    assert tools["get_outage_schedule"] is registry.get_outage_schedule
    assert tools["rag_search"] is registry.rag_search


def test_default_tools_fallback_when_server_unreachable(monkeypatch):
    """MCP_URL 有設但 server 連不上：回落直接呼叫，結果仍正確。"""
    from agent.tools import registry
    monkeypatch.setenv("MCP_URL", f"http://127.0.0.1:{_free_port()}/mcp")
    tools = registry.default_tools()
    assert tools["get_power_status"] is registry.get_power_status
    d = tools["get_power_status"]()
    assert d["records"][0]["date"] == "2026-11-30"
    assert d["records"][0]["reserve_rate_pct"] == 22.3


def test_mcp_call_failure_falls_back_to_direct(monkeypatch):
    """啟動要到工具清單，但呼叫失敗：單次呼叫回落直接呼叫，迴圈不停。"""
    from agent.tools import registry

    class FakeTool:
        def __init__(self, name):
            self.name = name

    async def fake_list(url):
        return [FakeTool("get_power_status")]

    async def fake_call(url, name, args):
        raise RuntimeError("server 掛了")

    monkeypatch.setenv("MCP_URL", "http://127.0.0.1:8001/mcp")
    monkeypatch.setattr(registry, "_mcp_list", fake_list)
    monkeypatch.setattr(registry, "_mcp_call", fake_call)
    tools = registry.default_tools()
    assert tools["get_power_status"] is not registry.get_power_status
    d = tools["get_power_status"]()
    assert d["records"][0]["date"] == "2026-11-30"
    assert d["records"][0]["reserve_rate_pct"] == 22.3


def test_normalize_mcp_url():
    from agent.tools.registry import _normalize_mcp_url
    assert _normalize_mcp_url("http://127.0.0.1:8001") == "http://127.0.0.1:8001/mcp"
    assert _normalize_mcp_url("http://127.0.0.1:8001/") == "http://127.0.0.1:8001/mcp"
    assert _normalize_mcp_url("http://127.0.0.1:8001/mcp") == "http://127.0.0.1:8001/mcp"


def test_mcp_client_path_with_live_server(monkeypatch, capsys):
    """對真的 streamable-http server：呼叫走 MCP 路徑，回傳 server 的結果。"""
    import threading
    import time

    from agent.tools import registry
    from mcp_server.server import mcp

    port = _free_port()
    thread = threading.Thread(
        target=lambda: mcp.run(transport="streamable-http", host="127.0.0.1", port=port),
        daemon=True)
    thread.start()
    # 等 server 起來（最多 15 秒）。
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            import asyncio
            asyncio.run(registry._mcp_list(f"http://127.0.0.1:{port}/mcp"))
            break
        except Exception:
            time.sleep(0.5)
    else:
        raise AssertionError("測試用 MCP server 沒有在時限內起來")

    # 把本機直接函式換成哨兵：走 MCP 才拿得到真資料，走回落會拿到哨兵。
    monkeypatch.setattr(registry, "get_power_status",
                        lambda date="": {"records": [], "sentinel": True})
    monkeypatch.setenv("MCP_URL", f"http://127.0.0.1:{port}")  # 不帶 /mcp，測自動補路徑
    tools = registry.default_tools()
    assert tools["get_power_status"] is not registry.get_power_status
    d = tools["get_power_status"]()
    assert "sentinel" not in d  # 不是回落的結果
    assert d["records"][0]["date"] == "2026-11-30"
    assert d["records"][0]["reserve_rate_pct"] == 22.3
    assert "[mcp] get_power_status" in capsys.readouterr().out
