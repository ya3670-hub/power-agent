"""歸因三段式答案格式測試：數據顯示／可能原因與出處／查不到的部分。

走確定性路由（不需要 LLM 金鑰），RAG 走 Qdrant 向量庫（需先跑
`uv run python rag/ingest.py` 建索引）；向量庫連不上時 RAG 走備援語料，
事件段落不在備援語料裡，09-18 的迴圈測試會失敗，要先確認向量庫狀態。
"""
import json

import pytest

from agent.answer import _classify_rag_hit, _parse_date, compose_power_answer
from agent.loop import run_loop
from agent.verify import verify
from mcp_server.server import decompose_change, get_outage_schedule
from rag.store import count


def _qdrant_ready() -> bool:
    """Qdrant 在跑且已有索引（chunk 數 > 0）。"""
    try:
        return count() > 0
    except Exception:
        return False

def _classify(text: str, qdate: str) -> str:
    return _classify_rag_hit(text, _parse_date(qdate))


# 事件日期窗口：09-17 事件段落在 09-28 不算當日原因；興達安檢至 10 月，
# 09-18 仍算仍在停機的原因，09-28 太遠不算；沒有日期的段落不算。
def test_classify_window_0917_event_not_a_cause_for_0928():
    text = ("2025 年 9 月 17 日，林口兩部機組故障停機，興達一部機組配合火災安檢停機，"
            "影響供電共 290 萬瓩。")
    assert _classify(text, "2025-09-28") == "ignore"
    assert _classify(text, "2025-09-18") == "cause"


def test_classify_window_ongoing_inspection_until_october():
    text = ("## 2025-09-14 2025 年 9 月 9 日晚間，興達新 2 號機試運轉氣爆，"
            "鄰近的興達新 1 號機停機安檢至 10 月，約 130 萬瓩。")
    assert _classify(text, "2025-09-14") == "cause"
    assert _classify(text, "2025-09-18") == "cause"  # 仍在安檢，結束日涵蓋問題日期
    assert _classify(text, "2025-09-28") == "ignore"  # 段落日期已超過 7 天


def test_classify_window_dateless_passage_is_not_a_cause():
    assert _classify("林口 1 號機破管停機，共少 80 萬瓩。", "2025-09-18") == "ignore"


def test_classify_window_recovery_note_still_out_without_end_date():
    # 恢復期段落只寫「仍在安檢」，沒有結束日：09-23 當日算，09-28 不算。
    text = ("2 號機仍待原廠換件，興達新 1 號機仍在安檢。當日日尖峰發生在 16:55 之前，"
            "三台機組全數未歸隊，所以 9 月 23 日備轉容量率 6.08%。")
    assert _classify(text, "2025-09-23") == "cause"
    assert _classify(text, "2025-09-28") == "ignore"


# (8) 2026-01-04：排程表原因已列在「可能原因」，「查不到的部分」不得再寫
# 「沒有具名原因可以解釋」；餘額是沒有每台機組數字可以對上的部分。
def test_compose_20260104_schedule_remainder_names_units():
    obs = [
        ("decompose_change", json.dumps(decompose_change("2026-01-04"),
                                        ensure_ascii=False)),
        ("rank_unit_changes", json.dumps(
            {"date": "2026-01-04", "vs": "last_week", "baseline_date": "2025-12-28",
             "error": "沒有 2026-01-04 這一天的每單位發電量資料（只覆蓋 "
                      "2026-06-01..2026-08-31，最近 3 個月、落後約 4 個月），"
                      "無法排名，不編造數字，也不改用別的日期。"},
            ensure_ascii=False)),
        ("get_outage_schedule", json.dumps(get_outage_schedule("2026-01-04"),
                                           ensure_ascii=False)),
        ("rag_search", json.dumps([], ensure_ascii=False)),
    ]
    ans = compose_power_answer("2026-01-04 備轉為什麼這麼低？", obs)
    s = _sections(ans)
    assert "林口#2" in s["s2"]
    assert "沒有具名原因可以解釋" not in ans
    assert "計畫性停機已列為具名原因" in s["s3"]
    assert "餘額約 -224.6 萬瓩" in s["s3"]


# (9) RAG 具名原因與排程表原因同時存在時，兩種出處都要交代，餘額只扣 RAG 數字。
def test_compose_rag_and_schedule_both_acknowledged():
    outage = {"date": "2025-09-18", "row_count": 2, "distinct_units": 2,
              "units": ["林口#2", "大潭#1"],
              "rows": [{"unit": "林口#2", "fuel": "燃煤",
                        "start_date": "2025-09-01", "end_date": "2025-09-30",
                        "note": "大修"},
                       {"unit": "大潭#1", "fuel": "燃氣",
                        "start_date": "2025-09-10", "end_date": "2025-09-25",
                        "note": "大修"}]}
    obs = [
        ("decompose_change", json.dumps(decompose_change("2025-09-18"),
                                        ensure_ascii=False)),
        ("rank_unit_changes", json.dumps(
            {"date": "2025-09-18", "vs": "last_week", "baseline_date": "2025-09-11",
             "error": "沒有 2025-09-18 這一天的每單位發電量資料，無法排名。"},
            ensure_ascii=False)),
        ("get_outage_schedule", json.dumps(outage, ensure_ascii=False)),
        ("rag_search", json.dumps(
            [{"text": "2025 年 9 月 17 日晚上，夜尖峰備轉容量率一度約 4%（橘燈）："
                      "林口 1 號機 9 月 16 日深夜破管、林口 2 號機 9 月 15 日勵磁故障、"
                      "興達新 1 號機配合火災安檢停機，三台機組影響供電共 290 萬瓩。",
              "source": "經濟部新聞 2025/09/18"}], ensure_ascii=False)),
    ]
    ans = compose_power_answer("2025-09-18 備轉為什麼這麼低？", obs)
    s = _sections(ans)
    assert "290 萬瓩" in s["s2"]
    assert "餘額約 -171.6 萬瓩" in s["s3"]
    assert "計畫性停機已列為具名原因" in s["s3"]
    assert "沒有具名原因可以解釋" not in ans


def _sections(answer: str) -> dict:
    """把三段式答案按標題切開；缺標題時該段為空字串。"""
    out = {"s1": "", "s2": "", "s3": ""}
    parts = answer.split("## ")
    for part in parts:
        for key, title in (("s1", "數據顯示"), ("s2", "可能原因與出處"),
                           ("s3", "查不到的部分")):
            if part.startswith(title):
                out[key] = part[len(title):]
    return out


def _section_order(answer: str) -> list:
    """三個標題在答案裡出現的順序。"""
    found = [(answer.find(f"## {t}"), t) for t in
             ("數據顯示", "可能原因與出處", "查不到的部分")]
    assert all(i >= 0 for i, _ in found), f"缺三段式標題：{answer[:400]}"
    return [t for _, t in sorted(found)]


def _loop_answer(question: str) -> str:
    r = run_loop(question)
    assert r["status"] == "done", f"迴圈未完成：{r['status']}，{r['answer'][:200]}"
    return r["answer"]

@pytest.mark.skipif(not _qdrant_ready(), reason="本機沒有 Qdrant 索引")
# (1) 2025-09-18：三段齊全且有序，第二段有 290 萬瓩與三台機組＋出處。
def test_loop_20250918_three_sections_with_source():
    ans = _loop_answer("2025-09-18 備轉為什麼這麼低？")
    assert _section_order(ans) == ["數據顯示", "可能原因與出處", "查不到的部分"]
    s = _sections(ans)
    assert "日尖峰" in s["s1"]
    assert "主要比較：對上週同一天（2025-09-11）" in s["s1"]
    assert "290 萬瓩" in s["s2"]
    assert "林口" in s["s2"] and "興達" in s["s2"]
    assert "來源" in s["s2"]
    # 具名原因 290 萬瓩只佔上週同日淨能力 −461.6 萬瓩缺口的一部分，餘額要寫出來。
    assert "171.6" in s["s3"]


# (2) 2025-08-17：只有數字拆解，第二段無具名原因，第三段寫出查不到什麼。
def test_loop_20250817_decomposition_only():
    ans = _loop_answer("2025-08-17 備轉為什麼這麼低？")
    assert _section_order(ans) == ["數據顯示", "可能原因與出處", "查不到的部分"]
    s = _sections(ans)
    assert "無具名原因" in s["s2"]
    assert "林口" not in s["s2"], "09-17 事件不可誤植到 08-17 的原因段"
    assert "每單位數據僅涵蓋最近 3 個月，本日無資料" in s["s1"]
    assert len(s["s3"].strip()) > 20
    assert "沒有具名原因可以解釋" in s["s3"] or "沒有當日可引用的事件來源" in s["s3"]


# (3) 2025-05-04（週日）：例行排程，不是事件。
def test_loop_20250504_routine_sunday():
    ans = _loop_answer("2025-05-04 備轉為什麼這麼低？")
    s = _sections(ans)
    assert "例行" in ans
    assert "無具名原因" in s["s2"]
    assert "林口" not in s["s2"] and "興達" not in s["s2"]
    assert "星期日" in s["s1"]


# (4) 驗證：具名原因沒有出處，驗證必須失敗。
def test_verify_fails_unsourced_named_cause():
    ans = ("## 數據顯示\n2025-09-18（星期四）日尖峰：備轉容量率 6.11%（黃燈），"
           "備轉容量 238.3 萬瓩，尖峰負載 3899.8 萬瓩，淨能力 4138.1 萬瓩。\n"
           "## 可能原因與出處\n林口#1 破管停機，影響供電。\n"
           "## 查不到的部分\n無未解釋餘額。\n【來源：台電公開資料】")
    ok, reason = verify(ans, "2025-09-18 備轉為什麼這麼低？")
    assert not ok
    assert "出處" in reason


# (5) 驗證：同一個具名原因附了出處，驗證通過。
def test_verify_passes_sourced_named_cause():
    ans = ("## 數據顯示\n2025-09-18（星期四）日尖峰：備轉容量率 6.11%（黃燈），"
           "備轉容量 238.3 萬瓩，尖峰負載 3899.8 萬瓩，淨能力 4138.1 萬瓩。\n"
           "## 可能原因與出處\n林口#1 破管停機，林口#2 故障，興達新 1 號機安檢，"
           "共影響供電 290 萬瓩（來源：經濟部新聞 2025-09-17）。\n"
           "## 查不到的部分\n餘額約 −171.6 萬瓩未指認。\n【來源：台電公開資料】")
    ok, reason = verify(ans, "2025-09-18 備轉為什麼這麼低？")
    assert ok, reason


# (6) 週末意識比較：2025-05-31（週六）以對上週六為主，不是只比週五。
def test_loop_20250531_compares_last_saturday():
    ans = _loop_answer("2025-05-31 備轉為什麼這麼低？")
    s = _sections(ans)
    assert "主要比較：對上週同一天（2025-05-24）" in s["s1"]
    assert "-921.0" in s["s1"]
    assert "注意：前一天是星期五" in s["s1"]


# (7) 部分解釋的餘額：2025-09-14 具名原因 130 萬瓩，餘額 −566.2 萬瓩要寫出。
def test_compose_20250914_partial_remainder():
    obs = [
        ("decompose_change", json.dumps(decompose_change("2025-09-14"),
                                        ensure_ascii=False)),
        ("rank_unit_changes", json.dumps(
            {"date": "2025-09-14", "vs": "last_week", "baseline_date": "2025-09-07",
             "error": "沒有 2025-09-14 這一天的每單位發電量資料（只覆蓋 "
                      "2026-06-01..2026-08-31，最近 3 個月、落後約 4 個月），"
                      "無法排名，不編造數字，也不改用別的日期。"},
            ensure_ascii=False)),
        ("get_outage_schedule", json.dumps(get_outage_schedule("2025-09-14"),
                                           ensure_ascii=False)),
        ("rag_search", json.dumps(
            [{"text": "2025 年 9 月 9 日興達新 2 號機試運轉氣爆，鄰近的"
                      "興達新 1 號機停機安檢至 10 月，約 130 萬瓩。",
              "source": "中央社 2025-09-16"}], ensure_ascii=False)),
    ]
    ans = compose_power_answer("2025-09-14 備轉為什麼這麼低？", obs)
    s = _sections(ans)
    assert "130 萬瓩" in s["s2"]
    assert "566.2" in s["s3"]
    assert "立霧" in s["s3"], "排程表僅命中立霧一筆，要寫進查不到的部分"
