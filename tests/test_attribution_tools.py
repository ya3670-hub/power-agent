"""歸因四件套新工具測試：decompose_change、rank_unit_changes、get_outage_schedule。

數字對已查證的每日資料與每單位資料核對；查不到的日期回傳清楚的
「沒有資料」說明，不編造數字，也不改用別的日期。
"""
import pytest

from mcp_server.server import decompose_change, get_outage_schedule, rank_unit_changes

# --- decompose_change ---

def test_decompose_20250918_prev_day():
    """2025-09-18 對前一天：備轉 −185.0 萬瓩，淨能力 −273.1、負載 −88.1。"""
    d = decompose_change("2025-09-18")
    assert d["date"] == "2025-09-18"
    assert d["weekday"] == "星期四"
    assert d["peak_kind"] == "日尖峰"
    assert d["reserve_rate_pct"] == 6.11
    assert d["reserve_萬瓩"] == 238.3
    assert d["peak_load_萬瓩"] == 3899.8
    assert d["net_capacity_萬瓩"] == 4138.1
    assert d["lamp"] == "黃燈"
    c = d["comparisons"]["prev_day"]
    assert c["baseline_date"] == "2025-09-17"
    assert c["reserve_rate_pp"] == pytest.approx(-4.50)
    assert c["reserve_萬瓩"] == pytest.approx(-185.0)
    assert c["net_capacity_萬瓩"] == pytest.approx(-273.1)
    assert c["peak_load_萬瓩"] == pytest.approx(-88.1)
    # 供給面 + 需求面 = 備轉變動：-273.1 + 88.1 = -185.0
    assert c["supply_萬瓩"] == pytest.approx(-273.1)
    assert c["demand_萬瓩"] == pytest.approx(88.1)
    assert c["supply_萬瓩"] + c["demand_萬瓩"] == pytest.approx(c["reserve_萬瓩"])


def test_decompose_20250918_last_week():
    """2025-09-18 對上週同一天（2025-09-11）：備轉 −395.4 萬瓩。"""
    d = decompose_change("2025-09-18")
    c = d["comparisons"]["last_week_same_weekday"]
    assert c["baseline_date"] == "2025-09-11"
    assert c["reserve_rate_pp"] == pytest.approx(-9.87)
    assert c["reserve_萬瓩"] == pytest.approx(-395.4)
    assert c["net_capacity_萬瓩"] == pytest.approx(-461.6)
    assert c["peak_load_萬瓩"] == pytest.approx(-66.2)
    assert c["supply_萬瓩"] + c["demand_萬瓩"] == pytest.approx(c["reserve_萬瓩"])


def test_decompose_20260122_both_baselines():
    """2026-01-22：對前一天備轉 −87.8，對上週同一天備轉 −494.4 萬瓩。"""
    d = decompose_change("2026-01-22")
    assert d["weekday"] == "星期四"
    assert d["reserve_rate_pct"] == 8.11
    prev = d["comparisons"]["prev_day"]
    assert prev["baseline_date"] == "2026-01-21"
    assert prev["reserve_rate_pp"] == pytest.approx(-3.03)
    assert prev["reserve_萬瓩"] == pytest.approx(-87.8)
    assert prev["net_capacity_萬瓩"] == pytest.approx(-34.2)
    assert prev["peak_load_萬瓩"] == pytest.approx(53.6)
    last = d["comparisons"]["last_week_same_weekday"]
    assert last["baseline_date"] == "2026-01-15"
    assert last["reserve_rate_pp"] == pytest.approx(-16.54)
    assert last["reserve_萬瓩"] == pytest.approx(-494.4)
    assert last["net_capacity_萬瓩"] == pytest.approx(-420.0)
    assert last["peak_load_萬瓩"] == pytest.approx(74.4)


def test_decompose_missing_date():
    """查不到的日期：回傳 error，不編造數字。"""
    d = decompose_change("2024-06-01")
    assert "error" in d
    assert "沒有" in d["error"] and "2024-06-01" in d["error"]
    assert "comparisons" not in d


# --- rank_unit_changes ---

def test_rank_20260621_last_week():
    """2026-06-21 對上週同一天：大潭 CC#4 掉最多，約 −433 MW。"""
    d = rank_unit_changes("2026-06-21")
    assert d["date"] == "2026-06-21"
    assert d["vs"] == "last_week"
    assert d["baseline_date"] == "2026-06-14"
    top = d["top_declines"][0]
    assert top["unit"] == "大潭CC#4"
    assert top["mean_mw"] == pytest.approx(169.8)
    assert top["baseline_mean_mw"] == pytest.approx(602.8)
    assert top["change_mw"] == pytest.approx(-433.0, abs=0.5)
    assert top["zero_periods"] == 100
    assert top["mw_1400"] == 0.0
    assert len(d["top_declines"]) == 5
    assert d["top_increases"], "升最多的機組也要列出"
    assert all(m["change_mw"] >= 0 for m in d["top_increases"])
    assert any("只有台電自有機組" in line for line in d["limits"])
    assert any("出力掉了不等於機組故障" in line for line in d["limits"])


def test_rank_20260621_prev_day():
    """vs=prev_day：基準日是前一天 2026-06-20。"""
    d = rank_unit_changes("2026-06-21", vs="prev_day")
    assert d["baseline_date"] == "2026-06-20"
    assert d["top_declines"], "前一天比較也要有排名"


def test_rank_outside_window():
    """每單位資料窗外（2025-09-18）：回傳沒有資料，不改用別的日期。"""
    d = rank_unit_changes("2025-09-18")
    assert "error" in d
    assert "沒有" in d["error"]
    assert "top_declines" not in d


def test_rank_bad_vs_falls_back_to_last_week():
    """vs 不是 last_week／prev_day 時，改用預設 last_week。"""
    d = rank_unit_changes("2026-06-21", vs="next_month")
    assert d["vs"] == "last_week"
    assert d["baseline_date"] == "2026-06-14"


# --- get_outage_schedule ---

def test_outage_20260104_16_rows_9_units():
    """2026-01-04：命中 16 列、9 台不同機組（列數，不是機組數）。"""
    d = get_outage_schedule("2026-01-04")
    assert d["row_count"] == 16
    assert d["distinct_units"] == 9
    assert {"林口#2", "台中#4", "大林#1", "大潭#1", "興達CC#3"} <= set(d["units"])
    for r in d["rows"]:
        assert r["start_date"] <= "2026-01-04" <= r["end_date"]
        assert r["unit"] and r["fuel"]
    assert any("2026 與 2027" in line for line in d["limits"])
    assert any("2025 年" in line for line in d["limits"])


def test_outage_20260122_18_rows():
    """2026-01-22：命中 18 列。"""
    d = get_outage_schedule("2026-01-22")
    assert d["row_count"] == 18


def test_outage_bad_row_never_matches():
    """來源日期有誤的台中#8 一列（結束早於開始）絕不命中任何日期。"""
    for date in ("2027-12-25", "2027-01-15", "2027-02-23", "2026-06-21"):
        d = get_outage_schedule(date)
        assert "台中#8" not in {r["unit"] for r in d["rows"]}


def test_outage_filter_by_unit():
    """指定機組：只回傳該機組的列。"""
    d = get_outage_schedule("2026-01-04", unit="林口#2")
    assert d["row_count"] >= 1
    assert all(r["unit"] == "林口#2" for r in d["rows"])
    assert d["distinct_units"] == 1


def test_outage_no_date():
    """沒指定日期：回傳 error，不猜日期。"""
    d = get_outage_schedule("")
    assert "error" in d


def test_outage_2025_short_overhaul_invisible():
    """2025-09-18 只命中橫跨到 2026 年的立霧一列；2025 年短期大修看不見。"""
    d = get_outage_schedule("2025-09-18")
    assert d["row_count"] == 1
    assert d["rows"][0]["unit"] == "立霧"


# --- registry 直接呼叫與路由 ---

def test_registry_direct_calls():
    """registry 的直接呼叫函式與 MCP server 回傳一致。"""
    from agent.tools import registry
    d = registry.decompose_change("2025-09-18")
    assert d["comparisons"]["prev_day"]["reserve_萬瓩"] == pytest.approx(-185.0)
    r = registry.rank_unit_changes("2026-06-21")
    assert r["top_declines"][0]["unit"] == "大潭CC#4"
    o = registry.get_outage_schedule("2026-01-04")
    assert o["row_count"] == 16


def test_registry_passes_through_real_no_data_error():
    """查不到的日期：registry 回傳工具原本的說明，不換成籠統的「尚未載入」。"""
    from agent.tools import registry
    r = registry.rank_unit_changes("2025-09-18")
    assert "沒有 2025-09-18 這一天的每單位發電量資料" in r["error"]
    d = registry.decompose_change("2024-06-01")
    assert "沒有 2024-06-01 這一天的每日供需資料" in d["error"]


def test_router_attribution_first():
    """歸因問題：先跑 decompose_change，再跑 rank、排程、RAG。"""
    from agent.router import route
    q = "2025-09-18 備轉為什麼這麼低？"
    assert route(q, []) == {"tool": "decompose_change",
                                   "args": {"date": "2025-09-18"}}
    obs = [("decompose_change", "{}")]
    assert route(q, obs)["tool"] == "rank_unit_changes"
    obs.append(("rank_unit_changes", "{}"))
    assert route(q, obs)["tool"] == "get_outage_schedule"
    obs.append(("get_outage_schedule", "{}"))
    assert route(q, obs)["tool"] == "rag_search"


def test_router_attribution_chinese_date():
    """中文日期「2025 年 9 月 18 日」也要認得。"""
    from agent.router import extract_date, route
    assert extract_date("2025 年 9 月 18 日備轉為什麼這麼低？") == "2025-09-18"
    assert route("2025 年 9 月 18 日備轉為什麼這麼低？", []) == {
        "tool": "decompose_change", "args": {"date": "2025-09-18"}}


def test_router_generic_still_rag_first():
    """一般問題維持先查 rag_search，不走歸因順序。"""
    from agent.router import route
    assert route("今天備轉容量率多少？", []) == {
        "tool": "rag_search", "args": {"query": "今天備轉容量率多少？"}}
    # 「怎麼樣」是問現況，不是問原因：不走歸因順序。
    assert route("最近一週備轉容量率趨勢怎麼樣？", []) == {
        "tool": "rag_search", "args": {"query": "最近一週備轉容量率趨勢怎麼樣？"}}
    assert route("2025-09-18 備轉怎麼掉這麼多？", []) == {
        "tool": "decompose_change", "args": {"date": "2025-09-18"}}
