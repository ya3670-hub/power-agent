"""預設工具（S1）：stub 模式下迴圈用的工具實作。

先讀真正的 MCP 資料（mcp_server/data/*.json，已查證的評估用資料子集）；讀不到或為空時
回傳「尚未載入」的說明，不編造備轉容量率、用電量或發電佔比。
rag_search 走真正的 RAG（Qdrant 向量庫，見 agent/tools/rag_search.py）。

MCP 呼叫路徑：MCP_URL 有設時，啟動先向 server 要工具清單，電力工具走
streamable-http 呼叫；server 連不上或呼叫失敗時回落到本機直接呼叫，迴圈不停。
"""
from __future__ import annotations

import asyncio
import json
import os
from urllib.parse import urlparse

_EMPTY_NOTE = "目前尚未載入已查證的台電資料（mcp_server/data 仍為空佔位符），請先以台電公開資料查證後填入。"

# server 提供的電力工具；rag_search 是本機 RAG，不走 MCP。
_MCP_TOOL_NAMES = ("get_power_status", "get_power_trend", "decompose_change",
                   "rank_unit_changes", "get_outage_schedule")


def get_power_status(date: str = "") -> dict:
    """查今日供電：有 MCP 真實資料就用它，否則回傳尚未載入。"""
    try:
        from mcp_server.server import get_power_status as real_get
        data = real_get(date=date)
        if data.get("records"):
            return data
    except Exception:
        pass
    return {"records": [], "note": _EMPTY_NOTE, "source": "台電公開資料（待填入）"}


def get_power_trend(days: int = 7) -> dict:
    """查趨勢：有 MCP 真實資料就用它，否則回傳尚未載入。"""
    try:
        from mcp_server.server import get_power_trend as real_get
        data = real_get(days=days)
        if data.get("records"):
            return data
    except Exception:
        pass
    return {"records": [], "days": days, "note": _EMPTY_NOTE,
            "source": "台電公開資料（待填入）"}


def decompose_change(date: str = "") -> dict:
    """數字拆解：有 MCP 真實資料就用它，否則回傳尚未載入。"""
    try:
        from mcp_server.server import decompose_change as real_get
        data = real_get(date=date)
        if "comparisons" in data or "error" in data:
            return data
    except Exception:
        pass
    return {"date": date, "error": _EMPTY_NOTE, "source": "台電公開資料（待填入）"}


def rank_unit_changes(date: str = "", vs: str = "last_week", top_n: int = 5) -> dict:
    """機組變動排名：有 MCP 真實資料就用它，否則回傳尚未載入。"""
    try:
        from mcp_server.server import rank_unit_changes as real_get
        data = real_get(date=date, vs=vs, top_n=top_n)
        if "top_declines" in data or "error" in data:
            return data
    except Exception:
        pass
    return {"date": date, "vs": vs, "baseline_date": "",
            "error": _EMPTY_NOTE, "source": "台電公開資料（待填入）"}


def get_outage_schedule(date: str = "", unit: str = "") -> dict:
    """查停機排程：有 MCP 真實資料就用它，否則回傳尚未載入。"""
    try:
        from mcp_server.server import get_outage_schedule as real_get
        data = real_get(date=date, unit=unit)
        if "rows" in data or "error" in data:
            return data
    except Exception:
        pass
    return {"date": date, "row_count": 0, "distinct_units": 0, "units": [],
            "rows": [], "error": _EMPTY_NOTE, "source": "台電公開資料（待填入）"}


def rag_search(query: str, k: int = 3) -> list:
    """查 RAG：委派給 agent/tools/rag_search.py（Qdrant 向量庫；失敗走備援語料）。"""
    from .rag_search import search as _real_search

    return _real_search(query, k=k)


def _mcp_url() -> str:
    """讀 MCP_URL；沒設就全部走本機直接呼叫。"""
    return os.environ.get("MCP_URL", "").strip()


def _normalize_mcp_url(url: str) -> str:
    """server 的 streamable-http 端點掛在 /mcp；只給 host 時自動補上路徑。"""
    return url.rstrip("/") + "/mcp" if urlparse(url).path.rstrip("/") == "" else url


async def _mcp_list(url: str) -> list:
    """啟動時向 server 要工具清單。"""
    from mcp import Client

    async with Client(url) as client:
        return (await client.list_tools()).tools


async def _mcp_call(url: str, name: str, args: dict) -> str:
    """呼叫一個 MCP 工具，回傳文字結果；server 回錯誤時拋錯，呼叫端回落直接呼叫。"""
    from mcp import Client

    async with Client(url) as client:  # 無狀態協定：每次呼叫獨立連線
        result = await client.call_tool(name, args)
    text = "\n".join(getattr(block, "text", "") for block in result.content)
    if result.is_error:
        raise RuntimeError(text or f"MCP 工具 {name} 回傳錯誤")
    return text


def _mcp_tool(url: str, name: str, direct):
    """包一層 MCP 呼叫：成功走 server，失敗回落本機直接呼叫，迴圈不停。"""
    def fn(**args):
        try:
            text = asyncio.run(_mcp_call(url, name, args))
        except Exception:
            return direct(**args)
        print(f"  [mcp] {name}:{json.dumps(args, ensure_ascii=False)[:80]}")
        try:
            return json.loads(text)
        except ValueError:
            return text
    fn.__name__ = name
    return fn


def default_tools() -> dict:
    """迴圈預設工具表：名稱 → 實作函式。

    MCP_URL 有設時，啟動先問 server 有哪些工具，有提供的就走 MCP 呼叫；
    問不到或沒提供時維持本機直接呼叫。
    """
    tools = {
        "get_power_status": get_power_status,
        "get_power_trend": get_power_trend,
        "decompose_change": decompose_change,
        "rank_unit_changes": rank_unit_changes,
        "get_outage_schedule": get_outage_schedule,
        "rag_search": rag_search,
    }
    url = _mcp_url()
    if not url:
        return tools
    url = _normalize_mcp_url(url)
    try:
        offered = {tool.name for tool in asyncio.run(_mcp_list(url))}
    except Exception:
        return tools  # server 連不上：全部走本機直接呼叫，迴圈不停
    for name in _MCP_TOOL_NAMES:
        if name in offered:
            tools[name] = _mcp_tool(url, name, tools[name])
    return tools
