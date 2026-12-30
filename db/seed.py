"""把 mcp_server/data/power_daily.json 寫進 MongoDB。

依 date upsert，可重複跑，不會重複寫入。
用法：uv run python -m db.seed
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# 直接跑 db/seed.py 也能找到專案根目錄。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.mongo import DAILY_COLLECTION, DB_NAME, get_client  # noqa: E402


def seed() -> int:
    """寫入 JSON 全量紀錄，回傳筆數；Mongo 連不上回傳 -1。"""
    data_path = Path(__file__).resolve().parent.parent / "mcp_server" / "data" / "power_daily.json"
    data = json.loads(data_path.read_text(encoding="utf-8"))
    client = get_client()
    if client is None:
        print("MongoDB 連不上，seed 失敗。")
        return -1
    col = client[DB_NAME][DAILY_COLLECTION]
    count = 0
    for record in data.get("records", []):
        col.replace_one({"date": record["date"]}, record, upsert=True)
        count += 1
    return count


if __name__ == "__main__":
    n = seed()
    if n < 0:
        raise SystemExit(1)
    print(f"寫入 {n} 筆每日紀錄到 {DB_NAME}.{DAILY_COLLECTION}。")
