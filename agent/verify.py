"""Harness 端的檢查（S1）：不相信規劃者自己說做完了，由 Harness 自己檢查。

答案須有電力資訊（備轉、尖峰、機組、停機、拆解等）並附引用來源；
出現停電保證語句或投資建議直接算錯；歸因答案裡具名原因（機組名＋
故障／大修等原因詞）沒有出處也算錯。回傳 (通過嗎, 失敗原因)。
"""
from __future__ import annotations

import re

POWER_KEYWORDS = ("備轉", "用電", "燈號", "尖峰", "機組", "大修", "停機",
                  "故障", "拆解", "查不到", "淨能力", "排程", "供電")

_UNIT_TOKENS = ("林口", "興達", "大潭", "通霄", "台中", "大林", "核三", "和平",
                "嘉惠", "明潭", "立霧", "觀音", "協和", "麥寮", "星彰", "森霸",
                "國光", "長生", "谷關", "德基", "天輪", "青山", "馬鞍", "大觀")
_REASON_WORDS = ("故障", "破管", "跳機", "跳脫", "大修", "歲修", "氣爆", "安檢",
                 "停機", "除役")
# 出處標記：具名原因同一段裡必須出現其中之一，才算有來源。
_CITATION_MARKERS = ("來源", "出處", "排程表", "經濟部", "中央社", "台電",
                     "新聞", "工商時報", "太報", "檢討報告")
_CAUSE_SECTION_RE = re.compile(r"## 可能原因與出處(.*?)(?:\n## |\Z)", re.S)


def _has_named_cause(text: str) -> bool:
    """一段文字是否主張了具名原因：出現機組名，同時出現原因詞。"""
    return any(u in text for u in _UNIT_TOKENS) and \
        any(w in text for w in _REASON_WORDS)


def _has_citation(text: str) -> bool:
    """一段文字是否附了出處標記。"""
    return any(m in text for m in _CITATION_MARKERS)


def _unsourced_cause_reason(answer: str) -> str:
    """具名原因沒有出處時回傳失敗原因，否則回傳空字串。

    有「可能原因與出處」一段時，只檢查該段（頁尾的來源不算該段的出處）；
    沒有分段的答案則檢查全文。
    """
    m = _CAUSE_SECTION_RE.search(answer)
    scope = m.group(1) if m else answer
    if _has_named_cause(scope) and not _has_citation(scope):
        return "具名原因（機組＋故障／大修等原因）沒有附出處：沒有來源的原因只能寫進「查不到的部分」"
    return ""


def verify(answer: str, question: str) -> tuple[bool, str]:
    """檢查草稿答案，通過回傳 (True, "")，沒通過回傳 (False, 原因)。"""
    if "保證不停電" in answer or "一定不會停電" in answer:
        return False, "答案出現停電保證語句，違反不保證停電規則"
    if "買股票" in answer or "賣股票" in answer or "建議買" in answer \
            or "建議賣" in answer or "推薦買" in answer or "推薦賣" in answer:
        return False, "答案出現投資建議，違反不給投資建議規則"
    reason = _unsourced_cause_reason(answer)
    if reason:
        return False, reason
    if not any(kw in answer for kw in POWER_KEYWORDS):
        return False, "答案沒有電力資訊（備轉、用電、燈號、尖峰等）"
    if "來源" not in answer:
        return False, "答案沒有附引用來源"
    return True, ""
