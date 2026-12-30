"""網頁 Demo（FastAPI）的測試：路由、頁面載入、問答端點。"""
import pytest
from fastapi.testclient import TestClient

from app.web import DEMO_QUESTION, app
from rag.store import count

client = TestClient(app)


def _qdrant_ready() -> bool:
    """Qdrant 在跑且已有索引（chunk 數 > 0）。"""
    try:
        return count() > 0
    except Exception:
        return False

def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_ask_page_loads():
    r = client.get("/")
    assert r.status_code == 200
    assert "問 Agent" in r.text
    assert DEMO_QUESTION in r.text


def test_dashboard_loads():
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "儀表板" in r.text


def test_api_stats_shape():
    r = client.get("/api/stats")
    assert r.status_code == 200
    data = r.json()
    assert "daily" in data and "queries" in data
    assert "eval" in data and "tests" in data and "health" in data

@pytest.mark.skipif(not _qdrant_ready(), reason="本機沒有 Qdrant 索引")
def test_api_ask_demo_question():
    # 走與 CLI 相同的迴圈；沒裝 RAG 時走備援語料，答案數字仍由 MCP 工具提供。
    # 歸因四件套 4 步＋迴圈驗證 1 步，共 5 步。
    r = client.post("/api/ask", json={"question": DEMO_QUESTION})
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "done"
    assert data["steps"] == 5
    assert data["verify"] == "PASS"
    assert "2025-09-18" in data["answer"]
    assert "6.11%" in data["answer"]
    assert "黃燈" in data["answer"]
    assert "290 萬瓩" in data["answer"]
    assert "數據顯示" in data["answer"]
    assert "可能原因與出處" in data["answer"]
    assert "查不到的部分" in data["answer"]


def test_api_ask_empty_question():
    r = client.post("/api/ask", json={"question": "   "})
    assert r.status_code == 400
