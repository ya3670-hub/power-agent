"""自建 MCP server（S1）：power-mcp。工具：get_power_status、get_power_trend、
decompose_change、rank_unit_changes、get_outage_schedule。

六個函式保持可直接 import（agent/tools/registry.py 在本機直接呼叫它們），
同時用 FastMCP 註冊成 MCP 工具；`python -m mcp_server.server` 會以
streamable-http 在 0.0.0.0:8001（可用 MCP_PORT 改）跑起真正的 server。

歸因四件套（decompose_change、rank_unit_changes、get_outage_schedule、
rag_search）回答「某一天備轉為什麼這麼低」：數字先拆解，再看機組變動
與停機排程，最後查精選大事記。數字一律是日尖峰數字。
"""
import json
import os
from datetime import date, timedelta
from pathlib import Path

from fastmcp import FastMCP

mcp = FastMCP("power-mcp")

DATA_DIR = Path(__file__).parent / "data"

# 燈號門檻（台電公開定義，定義不是當下數據）：綠燈備轉 10% 以上；
# 黃燈 6–10%；橘燈 6% 以下；紅燈備轉低於 90 萬瓩；黑燈低於 50 萬瓩。
LAMP_THRESHOLDS = {"green": "備轉 10% 以上", "yellow": "備轉 6–10%",
                    "orange": "備轉 6% 以下", "red": "備轉低於 90 萬瓩",
                    "black": "備轉低於 50 萬瓩"}

_WEEKDAY_ZH = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def _load(name: str) -> dict:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def _records_from_mongo() -> list | None:
    """先讀 MongoDB；連不上或沒資料回傳 None，呼叫端改讀 JSON。"""
    try:
        from db.mongo import get_all_daily
        records = get_all_daily()
    except Exception:
        return None
    return records or None


def _records_from_mongo_collection(name: str) -> list | None:
    """讀 MongoDB 指定集合；連不上或沒資料回傳 None，呼叫端改讀 JSON。"""
    try:
        from db.mongo import DB_NAME, get_client
        client = get_client()
        if client is None:
            return None
        rows = list(client[DB_NAME][name].find({}, {"_id": 0}))
    except Exception:
        return None
    return rows or None


def _load_daily() -> tuple[list, dict]:
    """回傳 (records, data)：Mongo 有資料就用它，否則讀 JSON 檔案。"""
    records = _records_from_mongo()
    data = _load("power_daily.json")
    if records is not None:
        return records, data
    return data.get("records", []), data


def _load_unit_daily() -> tuple[list, dict]:
    """回傳 (records, data)：Mongo unit_daily 有資料就用它，否則讀 JSON 檔案。"""
    rows = _records_from_mongo_collection("unit_daily")
    data = _load("unit_daily.json")
    if rows is not None:
        return rows, data
    return data.get("records", []), data


def _lamp(rate: float) -> str:
    if rate >= 10:
        return "綠燈"
    if rate >= 6:
        return "黃燈"
    return "橘燈"


def _shift(date_str: str, days: int) -> str:
    return (date.fromisoformat(date_str) + timedelta(days=days)).isoformat()


def _weekday(date_str: str) -> str:
    return _WEEKDAY_ZH[date.fromisoformat(date_str).weekday()]


def get_power_status(date: str = "") -> dict:
    # 有指定日期就取該日，否則取最新一筆。先讀 Mongo，連不上改讀 JSON。
    records, data = _load_daily()
    if date:
        picked = [r for r in records if r["date"] == date]
    else:
        picked = records[-1:] if records else []
    return {"records": picked, "lamp_cases": data.get("lamp_cases", []),
            "thresholds": LAMP_THRESHOLDS, "source": data.get("source", "")}


def get_power_trend(days: int = 7) -> dict:
    # 取最近 N 筆，並算最低 / 最高備轉容量率。先讀 Mongo，連不上改讀 JSON。
    records, data = _load_daily()
    records = sorted(records, key=lambda r: r["date"])[-days:]
    rates = [r["reserve_rate_pct"] for r in records]
    trend = {}
    if rates:
        trend = {"min_rate_pct": min(rates), "max_rate_pct": max(rates),
                 "all_green": all(r >= 10 for r in rates)}
    return {"records": records, "days": days, "trend": trend,
            "thresholds": LAMP_THRESHOLDS, "source": data.get("source", "")}


def _split(rec: dict, base: dict) -> dict:
    """對一個基準日拆解備轉變化：備轉變動 = 淨能力變動 − 尖峰負載變動。

    供給面是淨能力變動（淨能力掉，備轉跟著掉）；需求面是尖峰負載變動
    （負載升，備轉跟著掉）。佔比以備轉變動為分母，變動為 0 時不算佔比。
    """
    d_reserve = round(rec["reserve_萬瓩"] - base["reserve_萬瓩"], 1)
    d_net = round(rec["net_capacity_萬瓩"] - base["net_capacity_萬瓩"], 1)
    d_load = round(rec["peak_load_萬瓩"] - base["peak_load_萬瓩"], 1)
    out = {"baseline_date": base["date"],
           "reserve_rate_pp": round(rec["reserve_rate_pct"] - base["reserve_rate_pct"], 2),
           "reserve_萬瓩": d_reserve, "net_capacity_萬瓩": d_net,
           "peak_load_萬瓩": d_load,
           "supply_萬瓩": d_net, "demand_萬瓩": round(-d_load, 1)}
    if d_reserve:
        out["supply_share_pct"] = round(d_net / d_reserve * 100, 1)
        out["demand_share_pct"] = round(-d_load / d_reserve * 100, 1)
    else:
        out["supply_share_pct"] = None
        out["demand_share_pct"] = None
    return out


def decompose_change(date: str = "") -> dict:
    """數字拆解：指定日期的日尖峰數字，對前一天與上週同一天各算一次變化。

    備轉變動拆成供給面（淨能力變動）與需求面（尖峰負載變動），兩面相加
    等於備轉變動。數字一律是日尖峰數字，不是夜尖峰。
    沒指定日期取最新一天；查不到該日資料回傳 error，不編造數字。
    """
    records, data = _load_daily()
    by_date = {r["date"]: r for r in records}
    if not date:
        date = max(by_date) if by_date else ""
    rec = by_date.get(date)
    if rec is None:
        dates = sorted(by_date)
        span = f"{dates[0]}..{dates[-1]}" if dates else "無資料"
        return {"date": date, "error":
                f"沒有 {date} 這一天的每日供需資料（資料範圍 {span}），"
                "無法拆解，不編造數字。"}
    comparisons = {}
    for key, base_date in (("prev_day", _shift(date, -1)),
                           ("last_week_same_weekday", _shift(date, -7))):
        base = by_date.get(base_date)
        comparisons[key] = _split(rec, base) if base else {
            "baseline_date": base_date, "error": f"沒有 {base_date} 的資料，無法比較。"}
    return {"date": date, "weekday": _weekday(date), "peak_kind": "日尖峰",
            "reserve_rate_pct": rec["reserve_rate_pct"],
            "reserve_萬瓩": rec["reserve_萬瓩"],
            "peak_load_萬瓩": rec["peak_load_萬瓩"],
            "net_capacity_萬瓩": rec["net_capacity_萬瓩"],
            "lamp": rec.get("lamp", _lamp(rec["reserve_rate_pct"])),
            "comparisons": comparisons, "source": data.get("source", "")}


def rank_unit_changes(date: str = "", vs: str = "last_week", top_n: int = 5) -> dict:
    """機組變動排名：指定日期各機組平均出力，對上週同一天（預設）或前一天
    的變化，掉最多的在前，升最多的另外列出。

    只回答「哪裡變了」，不說為什麼變：出力掉了不等於機組故障，燃氣、
    水力機組的出力升降包含調度輪替，原因須以排程表或事件文字佐證。
    限制：只有台電自有機組，沒有民營電廠；只覆蓋最近 3 個月、落後約
    4 個月。查不到該日資料回傳 error，不編造數字，也不改用別的日期。
    """
    rows, data = _load_unit_daily()
    dates = sorted({r["date"] for r in rows})
    if not date:
        date = dates[-1] if dates else ""
    if vs not in ("last_week", "prev_day"):
        vs = "last_week"
    base_date = _shift(date, -7 if vs == "last_week" else -1)
    span = f"{dates[0]}..{dates[-1]}" if dates else "無資料"
    today = {r["unit"]: r for r in rows if r["date"] == date}
    if not today:
        return {"date": date, "vs": vs, "baseline_date": base_date, "error":
                f"沒有 {date} 這一天的每單位發電量資料（只覆蓋 {span}，"
                "最近 3 個月、落後約 4 個月），無法排名，不編造數字，"
                "也不改用別的日期。"}
    base = {r["unit"]: r for r in rows if r["date"] == base_date}
    if not base:
        return {"date": date, "vs": vs, "baseline_date": base_date, "error":
                f"沒有基準日 {base_date} 的每單位發電量資料，無法比較。"}
    movers = []
    for unit, r in today.items():
        b = base.get(unit)
        if b is None or r.get("mean_mw") is None or b.get("mean_mw") is None:
            continue
        movers.append({"unit": unit, "fuel": r.get("fuel", ""),
                       "mean_mw": r["mean_mw"], "baseline_mean_mw": b["mean_mw"],
                       "change_mw": round(r["mean_mw"] - b["mean_mw"], 1),
                       "zero_periods": r.get("zero_periods"),
                       "periods": r.get("periods"),
                       "mw_1400": r.get("mw_1400")})
    declines = sorted(movers, key=lambda m: m["change_mw"])[:max(1, top_n)]
    increases = sorted(movers, key=lambda m: -m["change_mw"])[:max(1, top_n)]
    return {"date": date, "vs": vs, "baseline_date": base_date,
            "top_declines": declines, "top_increases": increases,
            "limits": [
                "只有台電自有機組，沒有民營電廠（和平、嘉惠等皆無）。",
                f"只覆蓋 {span}，最近 3 個月、落後約 4 個月；"
                "2025 年的每單位數據已從官方來源取不到。",
                "出力掉了不等於機組故障：燃氣、水力機組的出力升降包含"
                "調度輪替，原因須以排程表或事件文字佐證。",
            ],
            "source": data.get("source", "")}


def get_outage_schedule(date: str = "", unit: str = "") -> dict:
    """查停機排程：指定日期正在計畫性停機（歲修／大修）的機組。

    命中數是列數，不是不同機組數（一部機組可能佔多列，備註 GT／ST
    是不同部件）。限制：年度只有 2026 與 2027，2025 年內開始、
    2025 年內結束的短期大修看不見。來源有一列日期疑似有誤
    （台中#8：2027-12-20..2027-02-23，結束早於開始），照原文保留，
    不會命中任何日期。沒指定日期回傳 error，不猜日期。
    """
    if not date:
        return {"date": date, "error": "請指定日期（YYYY-MM-DD），才能查計畫性停機。"}
    try:
        from db.outage_schedule import load_schedule, units_on_date
        doc = load_schedule()
        hits = units_on_date(doc, date)
    except Exception as e:  # noqa: BLE001 -- 排程檔讀不到時說清楚，不編造
        return {"date": date, "error": f"停機排程資料讀不到：{e}"}
    if unit:
        hits = [h for h in hits if h["unit"] == unit]
    distinct = sorted({h["unit"] for h in hits})
    return {"date": date, "row_count": len(hits),
            "distinct_units": len(distinct), "units": distinct,
            "rows": [{"unit": h["unit"], "fuel": h["fuel"],
                      "start_date": h["start_date"], "end_date": h["end_date"],
                      "note": h["note"]} for h in hits],
            "limits": [
                "年度只有 2026 與 2027（今、明兩年），每半年更新；"
                "2025 年內開始、2025 年內結束的短期大修看不見。",
                "排程是「暫定」，會滾動調整；只列計畫性停機，故障跳機不在這裡。",
                "命中數是列數，不是不同機組數。",
                "來源有一列日期疑似有誤（台中#8：2027-12-20..2027-02-23），"
                "照原文保留，不會命中任何日期。",
            ],
            "source": doc.get("source", "")}


# 註冊成 MCP 工具。mcp.tool() 會回傳原函式，所以上面六個函式仍可直接 import 呼叫。
mcp.tool(get_power_status)
mcp.tool(get_power_trend)
mcp.tool(decompose_change)
mcp.tool(rank_unit_changes)
mcp.tool(get_outage_schedule)

if __name__ == "__main__":
    # 跑起 streamable-http server（compose 裡的 mcp 服務就是這樣啟動）。
    mcp.run(transport="streamable-http", host="0.0.0.0",
            port=int(os.environ.get("MCP_PORT", "8001")))
