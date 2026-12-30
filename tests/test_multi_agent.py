"""Multi-Agent 的測試：三個 Worker 各自載入 Skill，分工跑歸因 Demo 題。"""
import json

from agent.loop import Harness
from agent.orchestrator import run
from agent.workers import analysis_worker, data_worker, report_worker
from agent.workers.common import load_skill

DEMO_Q = "2025-09-18 備轉為什麼這麼低？"
DEMO_Q2 = "2025-08-17 備轉為什麼這麼低？"
DEMO_Q3 = "2025-05-04 備轉為什麼這麼低？"
DEMO_QUESTIONS = (DEMO_Q, DEMO_Q2, DEMO_Q3)
SECTIONS = ("## 數據顯示", "## 可能原因與出處", "## 查不到的部分")

# 2025-09-18 的歸因四件套結果（形狀與 MCP 工具回傳一致；每單位數據不覆蓋
# 2025 年，所以 rank 回傳 error，排程表只命中立霧一筆）。
FAKE_OBSERVATIONS = [
    ("decompose_change", json.dumps({
        "date": "2025-09-18", "weekday": "星期四", "peak_kind": "日尖峰",
        "reserve_rate_pct": 6.11, "reserve_萬瓩": 238.3,
        "peak_load_萬瓩": 3899.8, "net_capacity_萬瓩": 4138.1, "lamp": "黃燈",
        "comparisons": {
            "last_week_same_weekday": {
                "baseline_date": "2025-09-11", "reserve_rate_pp": -9.87,
                "reserve_萬瓩": -395.4, "net_capacity_萬瓩": -461.6,
                "peak_load_萬瓩": -66.2, "supply_萬瓩": -461.6,
                "demand_萬瓩": 66.2, "supply_share_pct": 116.7,
                "demand_share_pct": -16.7},
            "prev_day": {
                "baseline_date": "2025-09-17", "reserve_rate_pp": -4.5,
                "reserve_萬瓩": -185.0, "net_capacity_萬瓩": -273.1,
                "peak_load_萬瓩": -88.1, "supply_萬瓩": -273.1,
                "demand_萬瓩": 88.1, "supply_share_pct": 147.6,
                "demand_share_pct": -47.6}},
        "source": "台電公開資料"})),
    ("rank_unit_changes", json.dumps({
        "date": "2025-09-18", "vs": "last_week", "baseline_date": "2025-09-11",
        "error": "沒有 2025-09-18 這一天的每單位發電量資料"
                 "（只覆蓋 2026-06-01..2026-08-31，最近 3 個月、落後約 4 個月），"
                 "無法排名，不編造數字，也不改用別的日期。"})),
    ("get_outage_schedule", json.dumps({
        "date": "2025-09-18", "row_count": 1, "distinct_units": 1,
        "units": ["立霧"], "rows": [{"unit": "立霧", "fuel": "水力",
                                      "start_date": "2025-07-01",
                                      "end_date": "2026-07-31",
                                      "note": "取水發電修復工程"}],
        "limits": ["年度只有 2026 與 2027（今、明兩年），每半年更新；"
                   "2025 年內開始、2025 年內結束的短期大修看不見。"],
        "source": "台電公開資料"})),
    ("rag_search", json.dumps([{
        "text": "2025 年 9 月 16 日，夜尖峰備轉約 4%（橘燈）：興達新 1 號機"
                "配合火災安檢、林口 1 號與 2 號機故障，共少 290 萬瓩。",
        "source": "台電公開資料"}])),
]
FAKE_DATA = {"observations": FAKE_OBSERVATIONS}

# 有機組變動排名的假資料：分析 Worker 要能讀出掉最多與升最多的機組。
FAKE_RANK_OK = [
    ("rank_unit_changes", json.dumps({
        "date": "2026-08-17", "vs": "last_week", "baseline_date": "2026-08-10",
        "top_declines": [
            {"unit": "大潭 CC#1", "fuel": "燃氣", "mean_mw": 0.0,
             "baseline_mean_mw": 720.5, "change_mw": -720.5,
             "zero_periods": 144, "periods": 144, "mw_1400": 0.0},
            {"unit": "通霄 CC#2", "fuel": "燃氣", "mean_mw": 100.0,
             "baseline_mean_mw": 450.0, "change_mw": -350.0,
             "zero_periods": 0, "periods": 144, "mw_1400": 100.0}],
        "top_increases": [
            {"unit": "台中 #5", "fuel": "燃煤", "mean_mw": 550.0,
             "baseline_mean_mw": 300.0, "change_mw": 250.0,
             "zero_periods": 0, "periods": 144, "mw_1400": 550.0}],
        "limits": ["只有台電自有機組，沒有民營電廠（和平、嘉惠等皆無）。"],
        "source": "台電公開資料"})),
    ("get_outage_schedule", json.dumps({
        "date": "2026-08-17", "row_count": 2, "distinct_units": 2,
        "units": ["大潭 CC#1", "通霄 CC#2"],
        "rows": [{"unit": "大潭 CC#1", "fuel": "燃氣",
                  "start_date": "2026-08-15", "end_date": "2026-08-20", "note": ""},
                 {"unit": "通霄 CC#2", "fuel": "燃氣",
                  "start_date": "2026-08-10", "end_date": "2026-08-25", "note": ""}],
        "limits": ["排程是「暫定」，會滾動調整；只列計畫性停機，故障跳機不在這裡。"],
        "source": "台電公開資料"})),
]


def test_each_worker_loads_its_skill():
    # 每個 Worker 的 Skill 都要有 frontmatter（name + description）與編號步驟。
    assert data_worker.load_skill()["name"] == "data-lookup"
    assert analysis_worker.load_skill()["name"] == "attribution-analysis"
    assert report_worker.load_skill()["name"] == "report-review"
    for worker in (data_worker, analysis_worker, report_worker):
        skill = worker.load_skill()
        assert skill["description"], f"{skill['name']} 缺 description"
        assert len(skill["steps"]) >= 3, f"{skill['name']} 步驟太少"
    # 舊範圍的工具與問題不得出現在 Worker Skill 裡。
    for worker in (data_worker, analysis_worker, report_worker):
        text = worker.load_skill()["text"]
        assert "get_power_status" not in text
        assert "get_power_trend" not in text
        assert "get_power_mix" not in text
        assert "check_alert" not in text


def test_shared_guidance_skill_loads():
    # 共用 Skill 也轉成同一格式：frontmatter + 編號步驟；歸因版 15 條規則。
    skill = load_skill("power_guidance")
    assert skill["name"] == "power-guidance"
    assert len(skill["steps"]) == 15
    assert "不保證是否停電" in skill["steps"][0]
    assert "燈號門檻" in skill["steps"][4]
    assert "三段" in skill["steps"][5]
    assert "三層" in skill["steps"][6]
    assert "3 天" in skill["steps"][10]
    assert "先條列拆解數字" in skill["steps"][14]


def test_data_worker_returns_decompose_numbers():
    # 資料 Worker 回傳數字層：當天數字＋兩個基準日＋供需分攤。
    harness = Harness(log=lambda *a, **k: None)
    state = harness.new_state(DEMO_Q)
    data = data_worker.run(harness, state)
    assert data["skill"] == "data-lookup"
    assert set(data["tools"]) == {"decompose_change", "rank_unit_changes",
                                  "get_outage_schedule", "rag_search"}
    dec = data["decompose"]
    assert dec is not None and data["decompose_error"] is None
    assert dec["date"] == "2025-09-18"
    assert dec["reserve_rate_pct"] == 6.11
    assert dec["reserve_萬瓩"] == 238.3
    assert dec["peak_load_萬瓩"] == 3899.8
    assert dec["net_capacity_萬瓩"] == 4138.1
    last_week = dec["comparisons"]["last_week_same_weekday"]
    assert last_week["baseline_date"] == "2025-09-11"
    assert last_week["supply_萬瓩"] == -461.6
    assert last_week["demand_萬瓩"] == 66.2
    prev_day = dec["comparisons"]["prev_day"]
    assert prev_day["baseline_date"] == "2025-09-17"
    assert prev_day["supply_萬瓩"] == -273.1
    assert prev_day["demand_萬瓩"] == 88.1


def test_data_worker_drives_shared_loop():
    harness = Harness(log=lambda *a, **k: None)
    state = harness.new_state(DEMO_Q)
    data_worker.run(harness, state)
    assert state.status == "done"  # 迴圈自己的驗證已通過
    assert all(e.get("worker") == "data" for e in state.trace)


def test_analysis_worker_returns_movers_and_schedule():
    analysis = analysis_worker.run({"observations": FAKE_RANK_OK})
    assert analysis["skill"] == "attribution-analysis"
    assert analysis["top_declines"][0]["unit"] == "大潭 CC#1"
    assert analysis["top_declines"][0]["change_mw"] == -720.5
    assert analysis["top_declines"][1]["unit"] == "通霄 CC#2"
    assert analysis["top_increases"][0]["unit"] == "台中 #5"
    assert analysis["rank_error"] is None
    assert analysis["schedule"]["row_count"] == 2
    assert analysis["schedule"]["distinct_units"] == 2
    assert analysis["schedule"]["units"] == ["大潭 CC#1", "通霄 CC#2"]
    assert analysis["schedule_error"] is None
    assert analysis["limits"], "覆蓋限制要寫清楚"
    assert analysis["warnings"] == []


def test_analysis_worker_without_unit_data():
    # 2025 年沒有每單位數據：排名算不出來要寫下原因，不要硬湊。
    analysis = analysis_worker.run(FAKE_DATA)
    assert analysis["top_declines"] == []
    assert analysis["top_increases"] == []
    assert analysis["rank_error"], "沒有每單位資料時要寫下原因"
    assert analysis["warnings"], "沒有紀錄時要寫下原因，不要硬湊"
    # 排程表還是要讀出來：2025-09-18 只命中立霧一筆。
    assert analysis["schedule"]["row_count"] == 1
    assert analysis["schedule"]["distinct_units"] == 1
    assert analysis["limits"], "排程表的覆蓋限制要寫清楚"


def test_report_worker_composes_three_sections_and_passes_review():
    analysis = analysis_worker.run(FAKE_DATA)
    report = report_worker.run(DEMO_Q, analysis, FAKE_DATA)
    assert report["skill"] == "report-review"
    for section in SECTIONS:
        assert section in report["answer"], f"答案缺了「{section[3:]}」一段"
    assert "6.11%" in report["answer"]
    assert "290" in report["answer"]
    assert report["review"] == "PASS"


def test_review_fail_for_unsourced_answer():
    answer = "2025-09-18：備轉容量率 6.11%（黃燈）。"  # 沒有來源
    result = report_worker.review(answer, FAKE_DATA)
    assert result.startswith("FAIL")
    assert "來源" in result


def test_review_fail_for_number_without_source():
    answer = ("2025-09-18：備轉容量率 99.9%（黃燈）。\n"
              "【來源：台電公開資料】")  # 99.9% 在資料裡找不到
    result = report_worker.review(answer, FAKE_DATA)
    assert result.startswith("FAIL")
    assert "99.9%" in result


def test_review_fail_for_date_without_source():
    answer = ("2025-09-18：備轉容量率 6.11%（黃燈），2025-01-01 也很低。\n"
              "【來源：台電公開資料】")  # 2025-01-01 不在這次查到的資料裡
    result = report_worker.review(answer, FAKE_DATA)
    assert result.startswith("FAIL")
    assert "2025-01-01" in result


def test_review_fail_for_missing_section():
    answer = ("## 數據顯示\n2025-09-18：備轉容量率 6.11%（黃燈）。\n\n"
              "## 可能原因與出處\n無具名原因 — 僅有數字拆解。\n\n"
              "【來源：台電公開資料】")  # 缺了「查不到的部分」
    result = report_worker.review(answer, FAKE_DATA)
    assert result.startswith("FAIL")
    assert "查不到" in result


def test_review_fail_for_banned_phrase():
    answer = ("2025-09-18：備轉容量率 6.11%（黃燈），保證不停電。\n"
              "【來源：台電公開資料】")
    result = report_worker.review(answer, FAKE_DATA)
    assert result.startswith("FAIL")
    assert "保證不停電" in result


def test_orchestrator_dispatches_all_three_workers():
    r = run(DEMO_Q)
    assert r["status"] == "done"
    assert r["steps"] == 5  # 歸因四件套 4 步＋迴圈驗證 1 步
    workers = [e.get("worker") for e in r["trace"]]
    assert workers.index("data") < workers.index("analysis") < workers.index("report")
    for section in SECTIONS:
        assert section in r["answer"]
    assert "2025-09-18" in r["answer"]
    assert "6.11%" in r["answer"]
    assert "黃燈" in r["answer"]
    assert "來源" in r["answer"]
    review = [e for e in r["trace"] if e.get("verdict") == "review"]
    assert review and review[0]["result_start"] == "PASS"
    analysis = [e for e in r["trace"] if e.get("verdict") == "analysis"]
    assert analysis and "排程命中" in analysis[0]["result_start"]


def test_review_correct_on_three_demo_questions():
    # 審查的百分比／日期逐筆對照觀察 JSON：三題三段式答案都不得誤判。
    for q in DEMO_QUESTIONS:
        r = run(q)
        assert r["status"] == "done", q
        for section in SECTIONS:
            assert section in r["answer"], q
        review = [e for e in r["trace"] if e.get("verdict") == "review"]
        assert review, q
        assert review[0]["result_start"] == "PASS", \
            f"{q} 審查誤判：{review[0]['result_start']}"


def test_orchestrator_export_still_needs_human():
    r = run("請幫我匯出這次電力追蹤摘要")
    assert r["status"] == "needs_human"
