"""報告 Worker（Multi-Agent）：組三段式歸因答案，再按審查清單檢查來源。

照 agent/skills/report_review.md 的步驟：答案用共用的組裝方式寫，
審查第一行寫 PASS 或 FAIL，FAIL 逐條列出要修正的地方。
"""
from __future__ import annotations

import re

from agent.answer import compose_power_answer

from .common import load_skill as _load_skill

SKILL_NAME = "report_review"


def load_skill() -> dict:
    """讀這個 Worker 的 Skill（frontmatter + 編號步驟）。"""
    return _load_skill(SKILL_NAME)

_BANNED = ("保證不停電", "一定不會停電", "建議買", "建議賣",
           "推薦買", "推薦賣", "買股票", "賣股票")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)%")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SECTIONS = ("## 數據顯示", "## 可能原因與出處", "## 查不到的部分")


def review(answer: str, data: dict) -> str:
    """審查答案：第一行 PASS 或 FAIL，FAIL 逐條列出要修正的地方。

    檢查四件事：有附來源、三段式答案三段都齊、每個百分比與日期都在查到的
    資料裡、沒有禁用語句。百分比只比數字本身，工具結果是 JSON，數字後面
    不一定有 %；日期只比 YYYY-MM-DD 寫法。答案格式不為審查改，數字對不上
    來源就是審查沒過。
    """
    problems = []
    if "來源" not in answer:
        problems.append("答案沒有附引用來源")
    if "## 數據顯示" in answer:  # 三段式答案：三段缺一不可
        for section in _SECTIONS:
            if section not in answer:
                problems.append(f"三段式答案缺了「{section[3:]}」一段")
    text = "\n".join(result for _, result in (data.get("observations") or []))
    for pct in sorted(set(_PCT_RE.findall(answer))):
        if pct not in text:
            problems.append(f"數字 {pct}% 在查到的資料裡找不到來源")
    for date in sorted(set(_DATE_RE.findall(answer))):
        if date not in text:
            problems.append(f"日期 {date} 在查到的資料裡找不到來源")
    for banned in _BANNED:
        if banned in answer:
            problems.append(f"答案出現禁用語句「{banned}」")
    if problems:
        return "FAIL\n" + "\n".join(f"- {p}" for p in problems)
    return "PASS"


def run(question: str, analysis: dict, data: dict) -> dict:
    """組答案並審查，回傳 {"skill", "answer", "citations", "review"}。"""
    skill = load_skill()  # 載不到 Skill 就不開工
    answer = compose_power_answer(question, data.get("observations") or [])
    return {"skill": skill["name"], "answer": answer,
            "citations": analysis.get("sources") or [],
            "review": review(answer, data)}
