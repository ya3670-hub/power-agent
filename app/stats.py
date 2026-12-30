"""儀表板統計：每日電力紀錄、執行日誌、評估結果、服務健康。

每日紀錄先讀 MongoDB，連不上改讀 JSON 檔案（與 MCP 工具相同做法）。
執行日誌只存在 MongoDB，連不上就顯示看不到，不編數字。
評估結果讀 eval/results/ 的結果檔；檔案不存在就顯示尚未執行。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

from db.mongo import get_all_daily, get_client

REPO_ROOT = Path(__file__).resolve().parent.parent
DAILY_JSON = REPO_ROOT / "mcp_server" / "data" / "power_daily.json"
EVAL_RESULTS = [REPO_ROOT / "eval" / "results" / "attribution_baseline.json",
                REPO_ROOT / "eval" / "results" / "baseline.json"]
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")

LAMP_ORDER = ["綠燈", "黃燈", "橘燈", "紅燈", "黑燈"]


def _daily_from_json() -> list:
    """讀 JSON 檔案的每日紀錄；檔案有問題回傳空串列。"""
    try:
        data = json.loads(DAILY_JSON.read_text(encoding="utf-8"))
        return data.get("records", [])
    except (OSError, ValueError, AttributeError):
        return []


def _daily_records() -> tuple[list, str]:
    """每日紀錄 + 來源（mongodb 或 json）；兩邊都沒有回傳空串列。"""
    records = get_all_daily()
    if records:
        return records, "mongodb"
    return _daily_from_json(), "json"


def _lamp_counts(records: list) -> dict:
    counts = {lamp: 0 for lamp in LAMP_ORDER}
    for record in records:
        lamp = record.get("lamp")
        if lamp in counts:
            counts[lamp] += 1
        elif lamp:
            counts[lamp] = counts.get(lamp, 0) + 1
    return {k: v for k, v in counts.items() if v}


def _query_stats() -> dict:
    """執行日誌統計；Mongo 連不上回傳 mongo_ok False。"""
    client = get_client()
    if client is None:
        return {"mongo_ok": False, "total": 0, "recent": [], "tool_counts": {}}
    try:
        logs = list(client["power_agent"]["agent_logs"].find({}, {"_id": 0}))
    except Exception:  # noqa: BLE001 -- 讀不到就當作沒有日誌
        return {"mongo_ok": False, "total": 0, "recent": [], "tool_counts": {}}
    logs.sort(key=lambda log: log.get("timestamp", ""), reverse=True)
    tool_counts: dict = {}
    for log in logs:
        for tool in log.get("tools") or []:
            tool_counts[tool] = tool_counts.get(tool, 0) + 1
    recent = [{"timestamp": log.get("timestamp", ""),
               "question": log.get("question", ""),
               "status": log.get("status", ""),
               "steps": log.get("steps", ""),
               "tools": log.get("tools") or []}
              for log in logs[:10]]
    return {"mongo_ok": True, "total": len(logs), "recent": recent,
            "tool_counts": dict(sorted(tool_counts.items(), key=lambda item: -item[1]))}


def _eval_result() -> dict:
    """最新評估結果；結果檔不存在回傳 ran False。"""
    for path in EVAL_RESULTS:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        return {"ran": True, "file": path.name,
                "version": data.get("eval_set_version", ""),
                "correct": data.get("correct"),
                "total": data.get("total"),
                "accuracy": data.get("accuracy")}
    return {"ran": False}


def _test_count() -> int:
    """tests/ 裡的測試函式數量（數 def test_）。"""
    count = 0
    for path in (REPO_ROOT / "tests").glob("test_*.py"):
        count += len(re.findall(r"^def test_", path.read_text(encoding="utf-8"),
                                flags=re.MULTILINE))
    return count


def _qdrant_ok() -> bool:
    try:
        with urllib.request.urlopen(QDRANT_URL.rstrip("/") + "/healthz", timeout=2) as res:
            return res.status == 200
    except Exception:  # noqa: BLE001 -- 連不上就是不健康
        return False


def collect_stats() -> dict:
    """收齊儀表板要顯示的數字；任何一項出錯都不讓整體失敗。"""
    records, source = _daily_records()
    records = sorted(records, key=lambda r: r.get("date", ""))
    latest = records[-1] if records else None
    return {
        "daily": {
            "source": source,
            "count": len(records),
            "start_date": records[0].get("date") if records else "",
            "end_date": latest.get("date") if latest else "",
            "lamp_counts": _lamp_counts(records),
            "latest": ({"date": latest.get("date"),
                        "reserve_rate_pct": latest.get("reserve_rate_pct"),
                        "reserve_萬瓩": latest.get("reserve_萬瓩"),
                        "peak_load_萬瓩": latest.get("peak_load_萬瓩"),
                        "lamp": latest.get("lamp")} if latest else None),
            "series": [[r.get("date"), r.get("reserve_rate_pct")] for r in records],
        },
        "queries": _query_stats(),
        "eval": _eval_result(),
        "tests": {"count": _test_count()},
        "health": {"qdrant": _qdrant_ok(), "mongo": get_client() is not None},
    }
