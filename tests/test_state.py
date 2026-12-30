"""agent/state.py 的測試：原子寫入的存檔／讀取往返。"""
import os
import tempfile

from agent.loop import Harness, Limits
from agent.state import State, load_state, save_state
from app.main import _resume

DEMO_Q = "今天備轉容量率多少？最近一週趨勢怎麼樣？今晚工廠該怎麼排程？"


def test_state_save_load_round_trip():
    s = State(question="今天備轉容量率多少？最近一週趨勢怎麼樣？今晚工廠該怎麼排程？", steps=2,
              messages=[{"role": "user", "content": "今天備轉容量率多少？最近一週趨勢怎麼樣？今晚工廠該怎麼排程？"}],
              trace=[{"step": 1, "tool": None, "verdict": "verify", "result_start": "PASS"}],
              status="done")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "state.json")
        assert save_state(s, path) == path
        loaded = load_state(path)
        assert loaded.question == s.question
        assert loaded.steps == 2
        assert loaded.messages == s.messages
        assert loaded.trace == s.trace
        assert loaded.status == "done"
        # 原子寫入：不會留下暫存檔，目錄裡只有目標檔案
        assert os.listdir(d) == ["state.json"]


def test_resume_continues_from_saved_steps(tmp_path, monkeypatch):
    # 測試不走 LLM：先清掉環境裡可能殘留的金鑰，改用確定性路由。
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    # 先跑一半：步數上限 2，迴圈停在 max_steps，狀態已存檔。
    state_path = str(tmp_path / "state.json")
    harness = Harness(state_path=state_path, limits=Limits(max_steps=2),
                      log=lambda *a, **k: None)
    state = harness.new_state(DEMO_Q)
    harness.run(state)
    assert state.status == "max_steps"
    assert state.steps == 2
    saved_trace = list(state.trace)
    assert [t["tool"] for t in saved_trace] == ["rag_search", "get_power_status"]

    # 續跑：從存檔繼續，不重跑前兩步。
    result, code = _resume(state_path, max_steps=8)
    assert code == 0
    assert result["status"] == "done"
    assert result["steps"] > 2  # 從第 2 步繼續，不是從頭跑
    assert result["trace"][:2] == saved_trace  # 前兩步還在，不是重跑
    assert "備轉" in result["answer"] and "來源" in result["answer"]


def test_resume_without_state_file(tmp_path, capsys):
    # 沒有狀態檔：說明原因，不偷偷重跑，結束碼非 0。
    result, code = _resume(str(tmp_path / "nope.json"), max_steps=8)
    assert result is None
    assert code == 1
    assert "找不到狀態檔" in capsys.readouterr().out


def test_resume_done_state_does_not_rerun(tmp_path, monkeypatch, capsys):
    # 測試不走 LLM：先清掉環境裡可能殘留的金鑰，改用確定性路由。
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    # 上次已完成：不用續跑，不重跑迴圈。
    state_path = str(tmp_path / "state.json")
    harness = Harness(state_path=state_path, limits=Limits(max_steps=2),
                      log=lambda *a, **k: None)
    state = harness.new_state(DEMO_Q)
    harness.run(state)
    result, _ = _resume(state_path, max_steps=8)
    assert result["status"] == "done"
    done_steps = result["steps"]
    result, code = _resume(state_path, max_steps=8)
    assert result is None
    assert code == 0
    assert "已經完成" in capsys.readouterr().out
    assert load_state(state_path).steps == done_steps  # 步數沒變，真的沒重跑
