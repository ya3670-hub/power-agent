"""回填台電每日供電歷史到 MongoDB 與 power_daily.json。

下載台電公開檔案 d006005（過去電力供需資訊）與 d006004（近三年每日尖峰備轉），
換算單位、推導燈號後寫入 power_agent.daily_records 與 mcp_server/data/power_daily.json。
用法：uv run python -m db.backfill
"""
from __future__ import annotations

import csv
import json
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.mongo import DAILY_COLLECTION, DB_NAME, get_client  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "db" / "raw"
DATA_DIR = ROOT / "mcp_server" / "data"

# 台電公開檔案（data.gov.tw dataset 19995、24945 指向的檔案）。
URL_006005 = "https://service.taipower.com.tw/data/opendata/apply/file/d006005/001.csv"
URL_006004 = "https://service.taipower.com.tw/data/opendata/apply/file/d006004/001.csv"
SOURCE_006005 = "台電公開資料 d006005/001.csv（data.gov.tw dataset 19995）"

# 燈號門檻（台電公開定義）：綠燈備轉 10% 以上；黃燈 6–10%；橘燈 6% 以下；
# 紅燈備轉低於 90 萬瓩；黑燈低於 50 萬瓩。
ANOMALY = {
    "2025-09-17": "夜尖峰備轉約 4%（橘燈）：興達新 1 號機配合火災安檢、林口 1 號與 2 號機故障，"
                   "共少 290 萬瓩；晚間 8 時後回升到 6% 以上。注意：當日公布的日尖峰備轉容量率 "
                   "10.61% 是白天尖峰時段的數字，夜間低點是另外一個時刻。"
}


def lamp_of(rate: float, reserve_萬瓩: float) -> str:
    """依備轉容量率與備轉容量推導燈號。"""
    if reserve_萬瓩 < 50:
        return "黑燈"
    if reserve_萬瓩 < 90:
        return "紅燈"
    if rate < 6:
        return "橘燈"
    if rate < 10:
        return "黃燈"
    return "綠燈"


def download(url: str, path: Path) -> None:
    """下載公開檔案；失敗就拋錯，不寫假資料。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "power-agent/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(path, "wb") as f:
        f.write(resp.read())


def parse_006005(path: Path) -> list:
    """解析 d006005，容量欄位 ×10 換算為萬瓩，原值留 as_published。"""
    records = []
    skipped = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            raw = row["日期"].strip()
            try:
                net = float(row["淨尖峰供電能力(萬瓩)"])
                peak = float(row["尖峰負載(萬瓩)"])
                reserve = float(row["備轉容量(萬瓩)"])
                rate = float(row["備轉容量率(%)"])
            except (ValueError, KeyError, TypeError):
                skipped.append(raw)
                continue
            d = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
            net10, peak10, res10 = round(net * 10, 1), round(peak * 10, 1), round(reserve * 10, 1)
            rec = {
                "date": d,
                "net_capacity_萬瓩": net10,
                "peak_load_萬瓩": peak10,
                "reserve_萬瓩": res10,
                "reserve_rate_pct": rate,
                "lamp": lamp_of(rate, res10),
                "source": SOURCE_006005,
                "as_published": {"net_capacity": net, "peak_load": peak, "reserve": reserve},
            }
            if d in ANOMALY:
                rec["anomaly"] = ANOMALY[d]
            records.append(rec)
    records.sort(key=lambda r: r["date"])
    return records, skipped


def cross_check(records: list, path: Path) -> list:
    """用 d006004 核對備轉容量與備轉容量率；差異超過容許值才列出。"""
    check = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            raw = row["日期"].strip()
            check[f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"] = row
    bad = []
    for r in records:
        row = check.get(r["date"])
        if row is None:
            continue
        if (abs(float(row["備轉容量(萬瓩)"]) - r["reserve_萬瓩"]) > 0.5
                or abs(float(row["備轉容量率(%)"]) - r["reserve_rate_pct"]) > 0.01):
            bad.append(r["date"])
    return bad


def missing_dates(records: list) -> list:
    """列出 2025-01-01 到來源最新日期之間缺失的日期（缺失就不補）。"""
    have = {r["date"] for r in records}
    last = date.fromisoformat(records[-1]["date"])
    out = []
    d = date(2025, 1, 1)
    while d <= last:
        if d.isoformat() not in have:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def write_json(records: list) -> None:
    """寫回 power_daily.json 全量，保留 lamp_cases 與單位說明。"""
    old = json.loads((DATA_DIR / "power_daily.json").read_text(encoding="utf-8"))
    doc = {
        "title": "台電每日尖峰備轉容量率",
        "coverage": f"{records[0]['date']}..{records[-1]['date']}，共 {len(records)} 天。",
        "unit": old["unit"],
        "source": "台電公開資料：過去電力供需資訊（data.gov.tw dataset 19995，檔案 "
                  "d006005/001.csv）與近三年每日尖峰備轉容量率（dataset 24945，檔案 "
                  "d006004/001.csv），下載於 2026-12-28",
        "records": records,
        "lamp_cases": old.get("lamp_cases", []),
    }
    (DATA_DIR / "power_daily.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def upsert_mongo(records: list) -> int:
    """依 date upsert 到 daily_records，可重複跑，不會重複寫入。"""
    client = get_client()
    if client is None:
        print("MongoDB 連不上，寫入失敗。")
        return -1
    col = client[DB_NAME][DAILY_COLLECTION]
    for r in records:
        col.replace_one({"date": r["date"]}, r, upsert=True)
    return col.count_documents({})


def main() -> int:
    p5 = RAW_DIR / "d006005.csv"
    p4 = RAW_DIR / "d006004.csv"
    download(URL_006005, p5)
    download(URL_006004, p4)
    records, skipped = parse_006005(p5)
    bad = cross_check(records, p4)
    missing = missing_dates(records)
    write_json(records)
    n = upsert_mongo(records)
    if n < 0:
        return 1
    print(f"回填 {len(records)} 筆：{records[0]['date']}..{records[-1]['date']}")
    print(f"MongoDB daily_records 共 {n} 筆；跳過無法解析 {len(skipped)} 筆 {skipped[:5]}")
    print(f"d006004 核對差異 {len(bad)} 筆 {bad[:5]}")
    print(f"區間內缺失日期 {len(missing)} 筆 {missing[:10]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
