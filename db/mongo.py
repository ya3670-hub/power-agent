"""MongoDB 接線：每日電力紀錄讀取、執行日誌寫入。

連線字串讀 MONGO_URI 環境變數；本機預設 mongodb://127.0.0.1:27017/power_agent。
Mongo 連不上時一律軟失敗（記警告、回傳空值），呼叫端改讀 JSON 檔案，迴圈照常跑完。
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from pymongo import MongoClient

logger = logging.getLogger(__name__)

DEFAULT_URI = "mongodb://127.0.0.1:27017/power_agent"
DB_NAME = "power_agent"
DAILY_COLLECTION = "daily_records"
LOG_COLLECTION = "agent_logs"

_clients: dict = {}


def get_client(uri: str | None = None):
    """依 MONGO_URI 連 MongoDB；連不上回傳 None，不拋錯。"""
    uri = uri or os.environ.get("MONGO_URI", DEFAULT_URI)
    if uri in _clients:
        return _clients[uri]
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=2000)
        client.admin.command("ping")
    except Exception as e:  # noqa: BLE001 -- 連不上就走 JSON 備援
        logger.warning("MongoDB 連不上（%s），改讀 JSON 檔案：%s", uri, e)
        return None
    _clients[uri] = client
    return client


def _collection(name: str):
    client = get_client()
    if client is None:
        return None
    return client[DB_NAME][name]


def get_daily(date: str) -> dict | None:
    """取某日紀錄；Mongo 連不上或沒該日就回傳 None。"""
    col = _collection(DAILY_COLLECTION)
    if col is None:
        return None
    try:
        return col.find_one({"date": date}, {"_id": 0})
    except Exception as e:  # noqa: BLE001
        logger.warning("讀 daily_records 失敗：%s", e)
        return None


def get_all_daily() -> list:
    """取全部每日紀錄（依日期升冪）；連不上回傳空串列。"""
    col = _collection(DAILY_COLLECTION)
    if col is None:
        return []
    try:
        return list(col.find({}, {"_id": 0}).sort("date", 1))
    except Exception as e:  # noqa: BLE001
        logger.warning("讀 daily_records 失敗：%s", e)
        return []


def get_recent_days(n: int = 7) -> list:
    """取最近 N 日紀錄（依日期升冪）；連不上回傳空串列。"""
    docs = get_all_daily()
    return docs[-n:] if n > 0 else []


def log_run(record: dict) -> bool:
    """寫一筆執行日誌到 agent_logs；連不上回傳 False，不拋錯。"""
    col = _collection(LOG_COLLECTION)
    if col is None:
        return False
    doc = {"timestamp": datetime.now(timezone.utc).isoformat(), **record}
    try:
        col.insert_one(doc)
    except Exception as e:  # noqa: BLE001
        logger.warning("寫 agent_logs 失敗：%s", e)
        return False
    return True
