"""MongoDB 接線測試：seed、讀取、寫日誌、連不上時的 JSON 備援。

需要本機 mongod 在跑；連不上時需要 Mongo 的測試自動跳過，
只有備援測試一定跑（它就是測連不上時的行為）。
"""
import pytest

pytest.importorskip("pymongo")

from db import mongo
from db.seed import seed


def _mongo_up() -> bool:
    return mongo.get_client() is not None


@pytest.mark.skipif(not _mongo_up(), reason="本機沒有 MongoDB")
def test_seed_idempotent():
    """seed 重複跑：寫入 JSON 全量筆數，不重複寫入。"""
    n = seed()
    assert n == len(mongo.get_all_daily())
    assert seed() == n
    assert len(mongo.get_all_daily()) == n


@pytest.mark.skipif(not _mongo_up(), reason="本機沒有 MongoDB")
def test_get_daily_and_recent():
    """讀單日與最近 7 日：數字與 JSON 查證資料一致。"""
    doc = mongo.get_daily("2026-11-30")
    assert doc is not None
    assert doc["reserve_rate_pct"] == 22.3
    assert doc["lamp"] == "綠燈"
    recent = mongo.get_recent_days(7)
    assert len(recent) == 7
    assert recent[-1]["date"] == "2026-11-30"
    assert [r["date"] for r in recent] == sorted(r["date"] for r in recent)


@pytest.mark.skipif(not _mongo_up(), reason="本機沒有 MongoDB")
def test_log_run_writes_agent_logs():
    """寫一筆執行日誌：agent_logs 多一筆。"""
    col = mongo.get_client()[mongo.DB_NAME][mongo.LOG_COLLECTION]
    before = col.count_documents({})
    assert mongo.log_run({"question": "測試", "tools": [], "steps": 1,
                          "status": "done", "answer": "測試答案"})
    assert col.count_documents({}) == before + 1


@pytest.mark.skipif(not _mongo_up(), reason="本機沒有 MongoDB")
def test_loop_logs_run():
    """跑一次迴圈：agent_logs 多一筆，問題與狀態都寫進去。"""
    from agent.loop import run_loop
    col = mongo.get_client()[mongo.DB_NAME][mongo.LOG_COLLECTION]
    before = col.count_documents({})
    result = run_loop("2026 年 11 月 30 日備轉容量率多少？燈號是什麼？")
    assert result["status"] == "done"
    assert col.count_documents({}) == before + 1
    doc = col.find_one(sort=[("timestamp", -1)])
    assert doc["question"] == "2026 年 11 月 30 日備轉容量率多少？燈號是什麼？"
    assert doc["status"] == "done"


def test_mongo_down_falls_back_to_json(monkeypatch):
    """Mongo 連不上：讀取回傳空值，MCP 工具改讀 JSON 檔案。"""
    monkeypatch.setenv("MONGO_URI", "mongodb://127.0.0.1:27999/power_agent")
    mongo._clients.clear()
    assert mongo.get_client() is None
    assert mongo.get_daily("2026-11-30") is None
    assert mongo.get_recent_days(7) == []
    assert mongo.log_run({"question": "測試"}) is False
    from mcp_server.server import get_power_status
    status = get_power_status(date="2026-11-30")
    assert status["records"] and status["records"][0]["reserve_rate_pct"] == 22.3
    mongo._clients.clear()
