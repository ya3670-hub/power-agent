"""編排器（Orchestrator，Multi-Agent 加分項）：按任務分派給三個 Worker。

資料 Worker 用共用迴圈（Harness）跑歸因四件套查台電公開資料與精選大事記，
分析 Worker 從工具結果做拆解（機組變動排名＋停機排程），報告 Worker 用共用
組裝寫三段式答案並按審查清單檢查來源。沒有第二套迴圈，三個 Worker 共用
同一套工具、路由、組裝與驗證，trace 用 worker 標分工（data → analysis → report）。
run() 回傳 {"answer", "trace", "steps", "status"}。
"""
from __future__ import annotations

from agent.loop import Harness, Limits
from agent.state import State

from .workers import analysis_worker, data_worker, report_worker


def _restore_observations(state: State) -> list:
    """從存檔的 trace 與對話紀錄還原已跑過的工具，路由器才不會重跑。"""
    tool_messages = [m.get("content", "") for m in state.messages if m.get("role") == "tool"]
    tool_steps = [t.get("tool") for t in state.trace
                  if t.get("tool") and t.get("verdict") != "ask"]
    return list(zip(tool_steps, tool_messages))


def _analysis_summary(analysis: dict) -> str:
    """分析結果寫成一行 trace 文字，給 Demo 看分工。"""
    parts = []
    declines = analysis.get("top_declines") or []
    if declines:
        top = declines[0]
        parts.append(f"機組變動最大：{top['unit']} {top['change_mw']:+.1f} MW")
    elif analysis.get("rank_error"):
        parts.append("機組變動無法排名（每單位數據無本日資料）")
    schedule = analysis.get("schedule")
    if schedule is not None:
        parts.append(f"排程命中 {schedule.get('row_count')} 列、"
                     f"{schedule.get('distinct_units')} 台不同機組")
    elif analysis.get("schedule_error"):
        parts.append("排程查不到")
    for line in (analysis.get("limits") or [])[:1]:
        parts.append(f"限制：{line}")
    return "；".join(parts) if parts else "拆解完成"


def run(user_question: str, state_path: str | None = None, max_steps: int = 8,
        state: State | None = None, tools: dict | None = None) -> dict:
    """編排器入口。回傳 {"answer", "trace", "steps", "status"}。

    state_path：有給就每步存檔（CLI 預設 state/agent.json）；state：續跑時
    傳入讀好的狀態，從中斷處繼續走資料 → 分析 → 報告，不重跑已完成的步驟。
    """
    harness = Harness(tools=tools, state_path=state_path,
                      limits=Limits(max_steps=max_steps),
                      log=lambda *a, **k: None)  # 過程不印，app/main.py 自己印 trace
    if state is None:
        state = harness.new_state(user_question)
    else:
        harness._observations = _restore_observations(state)  # 續跑前還原已跑過的工具紀錄
    data = data_worker.run(harness, state)  # 查資料：推共用迴圈跑歸因四件套
    if state.status == "needs_human":
        harness.run(state)  # 只寫執行日誌，狀態已是 needs_human，不會再跑
        return {"answer": harness.answer, "trace": state.trace,
                "steps": state.steps, "status": state.status}
    last = state.trace[-1] if state.trace else {}
    if last.get("verdict") == "verify" and str(last.get("result_start", "")).startswith("FAIL"):
        harness.run(state)  # 迴圈自己的驗證沒過：交回共用迴圈繼續修正
        return {"answer": harness.answer, "trace": state.trace,
                "steps": state.steps, "status": state.status}
    if state.status != "done":
        # 到步數上限：沿用迴圈的收尾（草稿或提示），不再組答案
        state.status = "max_steps"
        harness.answer = harness._draft or "目前還沒有通過驗證的答案，請提高步數上限後再試一次。"
        harness.run(state)  # 只寫執行日誌
        return {"answer": harness.answer, "trace": state.trace,
                "steps": state.steps, "status": state.status}
    analysis = analysis_worker.run(data)  # 做拆解：機組排名＋停機排程
    state.trace.append({"step": state.steps, "tool": None, "args": {},
                        "worker": "analysis", "verdict": "analysis",
                        "result_start": _analysis_summary(analysis)})
    report = report_worker.run(user_question, analysis, data)  # 組答案＋審查
    state.trace.append({"step": state.steps, "tool": None, "args": {},
                        "worker": "report", "verdict": "review",
                        "result_start": report["review"].splitlines()[0]})
    if not report["review"].startswith("PASS"):
        # 審查沒過：不直接出答案，交回共用迴圈自己的驗證收尾
        harness.run(state)
        return {"answer": harness.answer, "trace": state.trace,
                "steps": state.steps, "status": state.status}
    harness.answer = report["answer"]
    harness.run(state)  # 寫執行日誌，狀態已是 done，不會再跑
    return {"answer": harness.answer, "trace": state.trace,
            "steps": state.steps, "status": state.status}
