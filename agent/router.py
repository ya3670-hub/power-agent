"""決定下一步的路由器（S1）：先問 LLM，沒金鑰或 LLM 失敗時改用確定性 `route()`。

LLM 設定從環境變數讀：LLM_API_KEY、LLM_BASE_URL、LLM_MODEL，模型名稱不寫死。
只用已確認的範圍（歸因四件套、燈號門檻），不編造數字。
"""
from __future__ import annotations

import json
import os
import re
import time

from openai import OpenAI, RateLimitError

from .answer import compose_power_answer

STATUS_KEYWORDS = ("今天", "現在", "備轉", "燈號", "供電", "用電量")
TREND_KEYWORDS = ("趨勢", "最近", "一週", "一星期", "變化", "比較", "上升", "下降")
ATTRIBUTION_KEYWORDS = ("為什麼", "為何", "原因", "怎麼會", "怎麼掉", "怎麼降")
SCHEDULE_KEYWORDS = ("排程", "避開", "夜尖峰", "工廠", "產線", "資料中心")

_DATE_RE = re.compile(r"(\d{4})\s*[年\-/]\s*(\d{1,2})\s*[月\-/]\s*(\d{1,2})")

# 429 重試：最多試 3 次；每次重試前等幾秒（免費額度按分鐘算）。
_LLM_MAX_ATTEMPTS = 3
_LLM_RETRY_DELAYS = (5, 10)

def llm_think(question: str, messages: list) -> dict | None:
    """問 LLM 下一步。沒設 LLM_API_KEY 回傳 None，改用確定性 `route()`。

    金鑰、端點、模型從環境變數讀（LLM_API_KEY、LLM_BASE_URL、LLM_MODEL）。
    回傳和 `route()` 一樣的形狀：{"tool": <工具名稱或 None>, "args": {...}}
    或 {"tool": None, "answer": <草稿最終答案>}。Harness 不用跟著改。
    遇到 429（額度已滿）等幾秒重試，最多試 3 次，還是不行才回傳 None。
    """
    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        return None
    base_url = os.environ.get("LLM_BASE_URL")
    if not base_url:
        raise ValueError(
            "LLM_BASE_URL 未設定：已設 LLM_API_KEY 時必須同時設定 LLM_BASE_URL，"
            "寫在 .env（Gemini 用 https://generativelanguage.googleapis.com/v1beta/openai/，"
            "OpenAI 用 https://api.openai.com/v1）。"
        )
    model = os.environ.get("LLM_MODEL")
    if not model:
        raise ValueError(
            "LLM_MODEL 未設定：已設 LLM_API_KEY 時必須同時設定 LLM_MODEL，"
            "寫在 .env（模型名稱查供應商目前文件）。"
        )
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=120)
    last_error = None
    for attempt in range(_LLM_MAX_ATTEMPTS):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[*_to_api_messages(messages),
                          {"role": "user", "content": _ROUTE_INSTRUCTION}],
                temperature=0,
                response_format={"type": "json_object"},
            )
            text = (response.choices[0].message.content or "").strip()
            plan = json.loads(_extract_json(text))
            return _clean_plan(plan, question)
        except RateLimitError as e:
            # 免費額度按分鐘算，短暫爆掉等一下就好；重試 3 次還是不行就 fallback。
            last_error = e
            if attempt + 1 < _LLM_MAX_ATTEMPTS:
                wait = _LLM_RETRY_DELAYS[attempt]
                print(f"LLM 額度已滿（429），{wait} 秒後重試（第 {attempt + 2} 次）")
                time.sleep(wait)
        except Exception as e:  # noqa: BLE001 -- LLM 失敗改走確定性路由，不讓迴圈停下來
            print(f"LLM 呼叫失敗，改用確定性路由：{type(e).__name__}: {e}")
            return None
    print(f"LLM 呼叫失敗，改用確定性路由：RateLimitError: {last_error}")
    return None

# LLM 可以選的工具（唯讀工具 + 需人工確認的匯出）。
ROUTABLE_TOOLS = ("rag_search", "decompose_change", "rank_unit_changes",
                  "get_outage_schedule", "get_power_status", "get_power_trend",
                  "export_summary")

_ROUTE_INSTRUCTION = """你是規劃者，決定下一步只做一件事：挑一個工具，或給最終答案。
只輸出 JSON，不要其他文字。格式二選一：
{"tool": "工具名稱", "args": {...}} 或 {"tool": null, "answer": "最終答案草稿"}。
工具只能從下面挑，args 只能用列出的鍵：
- rag_search：{"query": "問題原文"}，先查資料再回答。歸因問題的事件段落由
  檢索層加權（`rag/store.py`：問題日期附近、含原因詞的 chunk 加分），
  路由器不再補原因詞。
- decompose_change：{"date": "2025-09-18"}，拆解某天備轉變化（對前一天與上週同一天）；問「為什麼這麼低」時先選它。
- rank_unit_changes：{"date": "2025-09-18", "vs": "last_week", "top_n": 5}，列出當天出力變動最大的機組；vs 只能是 last_week 或 prev_day。
- get_outage_schedule：{"date": "2026-01-04"}，查某天哪些機組在計畫性停機。
- get_power_status：{"date": ""}，查今日供電。
- get_power_trend：{"days": 7}，查最近幾天趨勢，days 只能是 1 到 30 的整數。
- export_summary：{"question": "問題原文"}，要匯出摘要時才選；選了之後迴圈會停下來等人工確認。
還沒查到資料就不要給最終答案；已經查到的資料都在對話紀錄裡，回答要根據那些數字，不要編造。"""


def _to_api_messages(messages: list) -> list:
    """把迴圈的對話紀錄轉成 API 接受的格式。

    迴圈的 tool 訊息沒有 tool_call_id，API 不接受，改成 user 訊息附上工具結果，內容不變。
    """
    out = []
    for m in messages:
        role = m.get("role")
        content = m.get("content", "")
        if role == "tool":
            out.append({"role": "user", "content": f"工具結果：{content}"})
        elif role in ("system", "user", "assistant"):
            out.append({"role": role, "content": content})
    return out


def _extract_json(text: str) -> str:
    """從模型回覆取出 JSON 字串（去掉 markdown 圍欄，只留第一個 { 到最後一個 }）。"""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.startswith("json"):
            text = text[4:].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"LLM 回覆不是 JSON：{text[:200]}")
    return text[start:end + 1]


def _clean_plan(plan, question: str) -> dict | None:
    """檢查 LLM 回的路由計畫，不合格式就回 None（改用確定性路由）。"""
    if not isinstance(plan, dict):
        return None
    tool = plan.get("tool")
    if tool is None:
        answer = plan.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            return None
        return {"tool": None, "answer": answer}
    if tool not in ROUTABLE_TOOLS:
        return None
    args = plan.get("args") or {}
    if not isinstance(args, dict):
        return None
    if tool == "get_power_trend":
        try:
            days = int(args.get("days", 7))
        except (TypeError, ValueError):
            days = 7
        return {"tool": tool, "args": {"days": max(1, min(30, days))}}
    if tool == "rag_search":
        query = args.get("query") or question
        return {"tool": tool, "args": {"query": str(query)}}
    if tool == "decompose_change":
        return {"tool": tool, "args": {"date": str(args.get("date", "") or "")}}
    if tool == "rank_unit_changes":
        vs = args.get("vs", "last_week")
        vs = vs if vs in ("last_week", "prev_day") else "last_week"
        try:
            top_n = int(args.get("top_n", 5))
        except (TypeError, ValueError):
            top_n = 5
        return {"tool": tool, "args": {"date": str(args.get("date", "") or ""),
                                       "vs": vs, "top_n": max(1, min(10, top_n))}}
    if tool == "get_outage_schedule":
        return {"tool": tool, "args": {"date": str(args.get("date", "") or ""),
                                       "unit": str(args.get("unit", "") or "")}}
    if tool == "get_power_status":
        return {"tool": tool, "args": {"date": str(args.get("date", ""))}}
    if tool == "export_summary":
        return {"tool": tool, "args": {"question": question}}
    return {"tool": tool, "args": {}}



def is_export_question(question: str) -> bool:
    """問題是不是要求匯出摘要（危險工具，要人工確認）。"""
    return "匯出" in question or "export" in question.lower()


def _has(question: str, keywords: tuple[str, ...]) -> bool:
    return any(kw in question for kw in keywords)


def extract_date(question: str) -> str:
    """從問題取出完整日期（YYYY-MM-DD；中文「2025 年 9 月 18 日」也認）。

    只有月日、沒有年份時回傳空字串，不猜年份。
    """
    m = _DATE_RE.search(question)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def is_attribution_question(question: str) -> bool:
    """問題是不是在問歸因（為什麼／原因，加上日期或備轉）。"""
    return _has(question, ATTRIBUTION_KEYWORDS) and (
        bool(extract_date(question)) or "備轉" in question)


def route(question: str, observations: list) -> dict:
    """確定性路由器。observations 是已跑過的工具紀錄 (工具名稱, 結果文字)。

    回傳 {"tool": <工具名稱或 None>, "args": {...}}；tool 為 None 時代表可給最終答案。
    歸因問題先跑 decompose_change，再跑 rank_unit_changes、get_outage_schedule、
    rag_search；一般問題維持先 rag_search 再查狀態／趨勢的順序。
    """
    done_tools = {tool for tool, _ in observations}
    if is_export_question(question):
        if "export_summary" not in done_tools:
            return {"tool": "export_summary", "args": {"question": question}}
        return {"tool": None, "answer": "追蹤摘要已準備好，匯出需要人工確認後才能執行。"}
    if is_attribution_question(question):
        date = extract_date(question)
        if "decompose_change" not in done_tools:
            return {"tool": "decompose_change", "args": {"date": date}}
        if "rank_unit_changes" not in done_tools:
            return {"tool": "rank_unit_changes",
                    "args": {"date": date, "vs": "last_week", "top_n": 5}}
        if "get_outage_schedule" not in done_tools:
            return {"tool": "get_outage_schedule", "args": {"date": date}}
        if "rag_search" not in done_tools:
            return {"tool": "rag_search", "args": {"query": question}}
        return {"tool": None, "answer": compose_power_answer(question, observations)}
    if "rag_search" not in done_tools:
        return {"tool": "rag_search", "args": {"query": question}}
    if _has(question, STATUS_KEYWORDS) and "get_power_status" not in done_tools:
        return {"tool": "get_power_status", "args": {}}
    if (_has(question, TREND_KEYWORDS) or _has(question, SCHEDULE_KEYWORDS)) \
            and "get_power_trend" not in done_tools:
        return {"tool": "get_power_trend", "args": {"days": 7}}
    return {"tool": None, "answer": compose_power_answer(question, observations)}
