"""資料 Worker（Multi-Agent）：歸因問題的數字層。

照 agent/skills/data_lookup.md 的步驟，用共用迴圈（Harness）跑歸因四件套；
把 decompose_change 的結果解析成當天數字＋兩個基準日的變化（供給面與
需求面分開），其餘工具結果原樣交給分析 Worker，不篩不改。
"""
from __future__ import annotations

import json

from .common import load_skill as _load_skill

SKILL_NAME = "data_lookup"


def load_skill() -> dict:
    """讀這個 Worker 的 Skill（frontmatter + 編號步驟）。"""
    return _load_skill(SKILL_NAME)


def _parse_decompose(result: str) -> dict | None:
    """decompose_change 的 JSON：有 comparisons 才是數字拆解，否則回傳 None。"""
    try:
        data = json.loads(result)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or "comparisons" not in data:
        return None
    return data


def run(harness, state) -> dict:
    """跑查資料階段：一步步推共用迴圈，直到草稿出來、需要人工或到步數上限。

    每一步的 trace 都標 worker="data"（迴圈自己的驗證那一步也屬於查資料
    階段；分析與報告 Worker 各有自己的 trace 條目）。
    回傳 {"skill", "observations", "decompose", "decompose_error", "tools"}。
    """
    skill = load_skill()  # 載不到 Skill 就不開工
    observations: list = []
    seen_tool_msgs = 0
    while state.status == "running" and state.steps < harness.limits.max_steps:
        before = len(state.trace)
        harness.step(state)
        for entry in state.trace[before:]:
            entry["worker"] = "data"
        tool_msgs = [m for m in state.messages if m.get("role") == "tool"]
        new_msgs = tool_msgs[seen_tool_msgs:]
        seen_tool_msgs = len(tool_msgs)
        msg_iter = iter(new_msgs)
        for entry in state.trace[before:]:
            if not entry.get("tool") or entry.get("verdict") == "ask":
                continue  # 問人那一步沒有工具結果，不列入觀察
            try:
                observations.append((entry["tool"], next(msg_iter).get("content", "")))
            except StopIteration:
                break
        last = state.trace[-1] if state.trace else {}
        if last.get("verdict") == "verify":
            break  # 草稿已出，交給分析與報告
    decompose = None
    decompose_error = None
    for tool, result in observations:
        if tool != "decompose_change":
            continue
        parsed = _parse_decompose(result)
        if parsed is not None:
            decompose = parsed
            continue
        try:
            err = json.loads(result)
            decompose_error = err.get("error") if isinstance(err, dict) else result
        except (TypeError, ValueError):
            decompose_error = result
    return {"skill": skill["name"], "observations": observations,
            "decompose": decompose, "decompose_error": decompose_error,
            "tools": [tool for tool, _ in observations]}
