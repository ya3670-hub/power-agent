"""台電機組大修停機排程表（dataset 35393，d006008）查詢。

把排程 CSV 轉成 mcp_server/data/outage_schedule.json，並回答「某日有哪些機組
在計畫性停機」。排程是「暫定」，會滾動調整；年度只有今、明兩年。
用法：uv run python -m db.outage_schedule 2026-01-04
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_PATH = ROOT / "db" / "raw" / "d006008.csv"
DATA_PATH = ROOT / "mcp_server" / "data" / "outage_schedule.json"

URL_006008 = "https://service.taipower.com.tw/data/opendata/apply/file/d006008/001.csv"
SOURCE_006008 = "台電公開資料 d006008/001.csv（data.gov.tw dataset 35393）"


def _norm_date(raw: str) -> str:
    """YYYYMMDD 轉 YYYY-MM-DD。"""
    raw = raw.strip()
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"


def parse_csv(path: Path = RAW_PATH) -> list:
    """解析排程 CSV，一列一筆停機區間。"""
    records = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            rec = {
                "unit": row["機組名稱"].strip(),
                "fuel": row["能源別"].strip(),
                "year": int(row["年度"]),
                "start_date": _norm_date(row["開始日期"]),
                "end_date": _norm_date(row["結束日期"]),
                "note": row["備註"].strip(),
                "source": SOURCE_006008,
            }
            if rec["start_date"] > rec["end_date"]:
                # 來源原文如此（例如台中#8：2027-12-20..2027-02-23），不自行改寫；
                # 標註後該列不會命中任何日期。
                rec["note"] = (rec["note"] + "；" if rec["note"] else "") + \
                    "來源日期疑似有誤（結束早於開始），照原文保留。"
            records.append(rec)
    records.sort(key=lambda r: (r["start_date"], r["unit"]))
    return records


def write_json(records: list) -> None:
    """寫回 outage_schedule.json，檔頭寫明覆蓋限制。"""
    doc = {
        "title": "台電未來兩年機組大修停機排程",
        "source": SOURCE_006008,
        "download_url": URL_006008,
        "raw_file": "db/raw/d006008.csv",
        "coverage": "年度只有 2026 與 2027（今、明兩年），每半年更新（6 月、12 月）；"
                    "排程是「暫定」，會滾動調整。",
        "limits": [
            "2025 年內開始、2025 年內結束的短期大修看不見；只有橫跨到 2026 年的"
            "長期停機才會出現（例如立霧水力 2025-07-01 至 2026-07-31 取水發電修復工程）。",
            "排程表只列計畫性停機，故障跳機不在這裡。",
            "一列是一部機組的一個部件（備註 GT／ST），同一機組可能佔多列；"
            "查某日命中數是列數，不是不同機組數（例如 2026-01-04 命中 16 列、"
            "9 台不同機組）。",
            "來源有一列日期疑似有誤（台中#8：2027-12-20..2027-02-23，結束早於"
            "開始），照原文保留並在該列備註標註，不自行改寫；該列不會命中任何日期。",
        ],
        "records": records,
    }
    DATA_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def load_schedule(path: Path = DATA_PATH) -> dict:
    """讀 outage_schedule.json，回傳整份文件。"""
    return json.loads(path.read_text(encoding="utf-8"))


def units_on_date(doc: dict, date_str: str) -> list:
    """回傳指定日期正在計畫性停機的機組（start_date <= 日期 <= end_date）。"""
    return [r for r in doc["records"]
            if r["start_date"] <= date_str <= r["end_date"]]


def main(argv: list) -> int:
    if len(argv) < 2:
        print("用法：uv run python -m db.outage_schedule YYYY-MM-DD")
        return 1
    date_str = argv[1]
    if not DATA_PATH.exists():
        write_json(parse_csv())
    doc = load_schedule()
    hits = units_on_date(doc, date_str)
    print(f"{date_str} 計畫性停機 {len(hits)} 台：")
    for r in hits:
        note = f"（{r['note']}）" if r["note"] else ""
        print(f"  {r['unit']}（{r['fuel']}）{r['start_date']}..{r['end_date']}{note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
