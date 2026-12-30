"""S1 Agent 迴圈的測試（stub 模式——不需要 LLM 金鑰）。"""
from pathlib import Path

from agent.loop import MAX_STEPS, run_loop, system_prompt

DEMO_Q = "今天備轉容量率多少？最近一週趨勢怎麼樣？今晚工廠該怎麼排程？"


def test_system_prompt_loads_skill():
    # 真的 Skill 檔內容要進 system prompt，S3 改 Skill 才會影響 LLM。
    root = Path(__file__).resolve().parent.parent
    prompt = system_prompt(root)
    assert "# 電力問答規則（power_guidance.md）" in prompt
    assert "Power Guidance Skill" in prompt


def test_system_prompt_loads_skill_from_workspace(tmp_path):
    # 臨時工作區放一條假規則，確認讀的是 Skill 檔內容，不只是標題。
    skill_dir = tmp_path / "agent" / "skills"
    skill_dir.mkdir(parents=True)
    (skill_dir / "power_guidance.md").write_text("# 測試規則標記\n", encoding="utf-8")
    prompt = system_prompt(tmp_path)
    assert "# 電力問答規則（power_guidance.md）" in prompt
    assert "測試規則標記" in prompt


def test_system_prompt_without_skill(tmp_path):
    # Skill 檔不存在時不報錯，只回基本 prompt。
    prompt = system_prompt(tmp_path)
    assert "電力問答規則" not in prompt
    assert prompt.startswith("你是在台電供電變化歸因助手裡工作的 agent")


def test_max_steps():
    assert MAX_STEPS == 8


def test_max_steps_enforced():
    # 電力 Demo 需要 rag_search + get_power_status + get_power_trend + 檢查（4 步）；
    # 步數上限設為 1 時，迴圈必須在第 1 步停下，狀態為 max_steps。
    r = run_loop(DEMO_Q, max_steps=1)
    assert r["status"] == "max_steps"
    assert r["steps"] == 1


def test_alert_question():
    # 警戒問題：備轉掉到黃燈，一定要提及燈號、備轉或提醒，且附來源。
    r = run_loop("今天備轉容量率掉到黃燈了嗎？")
    assert r["status"] == "done"
    assert "黃燈" in r["answer"] or "備轉" in r["answer"]
    assert "來源" in r["answer"]


def test_trend_routes_to_get_power_trend():
    calls = []

    def fake_get_power_trend(days=7):
        calls.append(days)
        return {"records": [], "note": "stub"}

    tools = {
        "rag_search": lambda query="", k=3: [{"text": "stub", "source": "stub"}],
        "get_power_status": lambda date="": {"records": [], "note": "stub"},
        "get_power_trend": fake_get_power_trend,
    }
    r = run_loop("最近一週備轉容量率趨勢怎麼樣？", tools=tools)
    assert calls, "trend question must call get_power_trend"
    assert any(t["tool"] == "get_power_trend" for t in r["trace"])


def test_export_needs_human():
    r = run_loop("請幫我匯出這次電力追蹤摘要")
    assert r["status"] == "needs_human"


def test_power_demo_done():
    r = run_loop(DEMO_Q)
    assert r["status"] == "done"
    assert "備轉" in r["answer"]
    assert "來源" in r["answer"]  # Harness 的檢查要求答案附引用來源標記
