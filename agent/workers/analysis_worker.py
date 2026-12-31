"""分析 Worker（Multi-Agent）：歸因問題的拆解層。

照 agent/skills/attribution_analysis.md 的步驟，只用資料 Worker 給的工具
結果：機組變動排名（哪裡變了，不說為什麼變）與停機排程（列數與不同機組
數分開講），再寫清楚兩者的覆蓋限制。
"""
from __future__ import annotations

import json

from .common import load_skill as _load_skill

SKILL_NAME = "attribution_analysis"


def load_skill() -> dict:
    """讀這個 Worker 的 Skill（frontmatter + 編號步驟）。"""
    return _load_skill(SKILL_NAME)


def _parse(observations: list, tool: str) -> dict | None:
    """某個工具的結果 JSON；解析失敗或不是 dict 時回傳 None。"""
    for name, result in observations:
        if name != tool:
            continue
        try:
            data = json.loads(result)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _sources(observations: list) -> list:
    """工具結果裡寫的來源，整理成一份清單。"""
    out = []
    for _, result in observations:
        try:
            data = json.loads(result)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and data.get("source") and data["source"] not in out:
            out.append(data["source"])
    return out


def run(data: dict) -> dict:
    """做拆解，回傳 {"skill", "date", "top_declines", "top_increases",
    "rank_error", "schedule", "schedule_error", "limits", "sources", "warnings"}。"""
    skill = load_skill()  # 載不到 Skill 就不開工
    observations = data.get("observations") or []
    rank = _parse(observations, "rank_unit_changes")
    outage = _parse(observations, "get_outage_schedule")
    warnings = []
    top_declines, top_increases, rank_error = [], [], None
    if rank is None:
        rank_error = "沒有跑 rank_unit_changes，機組變動無法排名"
    elif rank.get("error"):
        rank_error = str(rank["error"])
    else:
        top_declines = rank.get("top_declines") or []
        top_increases = rank.get("top_increases") or []
    schedule, schedule_error = None, None
    if outage is None:
        schedule_error = "沒有跑 get_outage_schedule，排程查不到"
    elif outage.get("error"):
        schedule_error = str(outage["error"])
    else:
        schedule = {"date": outage.get("date"),
                    "row_count": outage.get("row_count"),
                    "distinct_units": outage.get("distinct_units"),
                    "units": outage.get("units") or [],
                    "rows": outage.get("rows") or []}
    limits = []
    for src in (rank, outage):
        if isinstance(src, dict):
            for line in src.get("limits") or []:
                if line not in limits:
                    limits.append(line)
    if rank_error:
        warnings.append(rank_error)
    if schedule_error:
        warnings.append(schedule_error)
    date = (data.get("decompose") or {}).get("date")
    return {"skill": skill["name"], "date": date,
            "top_declines": top_declines, "top_increases": top_increases,
            "rank_error": rank_error, "schedule": schedule,
            "schedule_error": schedule_error, "limits": limits,
            "sources": _sources(observations), "warnings": warnings}
