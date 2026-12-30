"""每月存檔台電每單位發電量歷史（dataset 37331，d006010），彙整為每日表。

下載台電公開檔案 d006010/001.json（約 196 MB、約 200 萬筆、151 台機組，每 10 分鐘
一筆淨發電量 MW），串流解析後彙整為每機組每日一列（平均出力、零出力時段數、
14:00 出力），寫入 mcp_server/data/unit_daily.json 與 MongoDB unit_daily。
用法：uv run python -m db.archive_units

限制（每月重跑前先看懂）：(1) 檔案只有最近 3 個月、落後約 4 個月（每月月底更新
「三個月前」的資料），2025 年的每單位數據已從官方來源取不到；(2) 只有台電自有
機組，沒有民營電廠（和平、嘉惠等皆無）；(3) 數字會動不等於故障，須佐證；解析時
容許負值（機組自用電）。排程：每月下載一次存檔，否則評估案例永遠只能用最近
3 個月的天數。
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.mongo import DB_NAME, get_client  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "db" / "raw"
DATA_DIR = ROOT / "mcp_server" / "data"

URL_006010 = "https://service.taipower.com.tw/data/opendata/apply/file/d006010/001.json"
SOURCE_006010 = "台電公開資料 d006010/001.json（data.gov.tw dataset 37331）"
COLLECTION = "unit_daily"
CHUNK = 1024 * 1024  # 串流下載與解析都用 1 MB 區塊，不把整個回應載入記憶體兩次

# 單筆紀錄是扁平物件，沒有巢狀大括號，可用正則式從串流緩衝區逐筆取出。
RECORD_RE = re.compile(
    r'\{"FUEL_TYPE":"(?P<fuel>[^"]*)","UNIT_NAME":"(?P<unit>[^"]*)",'
    r'"DATETIME":"(?P<dt>[^"]*)","NET_P":"(?P<net>[^"]*)"\}'
)


def download(url: str, path: Path, retries: int = 3) -> int:
    """串流下載，支援斷點續傳（Range）與重試；回傳位元組數。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, retries + 1):
        downloaded = path.stat().st_size if path.exists() else 0
        try:
            head = urllib.request.Request(url, method="HEAD",
                                          headers={"User-Agent": "power-agent/1.0"})
            with urllib.request.urlopen(head, timeout=60) as resp:
                total = resp.headers.get("Content-Length")
            if total is not None and downloaded == int(total):
                print(f"原始檔已完整（{downloaded} 位元組），跳過下載。")
                return downloaded
        except Exception:  # noqa: BLE001 -- HEAD 失敗就直接續傳下載
            pass
        headers = {"User-Agent": "power-agent/1.0"}
        if downloaded:
            headers["Range"] = f"bytes={downloaded}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                total = resp.headers.get("Content-Length")
                total = int(total) + downloaded if total is not None else None
                mode = "ab" if downloaded and resp.status == 206 else "wb"
                if mode == "wb":
                    downloaded = 0
                with open(path, mode) as f:
                    while True:
                        block = resp.read(CHUNK)
                        if not block:
                            break
                        f.write(block)
                        downloaded += len(block)
                if total is not None and downloaded != total:
                    raise IOError(f"下載不完整：{downloaded} / {total} 位元組")
                return downloaded
        except Exception as e:  # noqa: BLE001 -- 重試，耗盡才拋錯
            print(f"下載第 {attempt} 次失敗：{e}")
            if attempt == retries:
                raise
            time.sleep(5 * attempt)
    raise IOError("下載失敗")


def parse_daily(path: Path) -> tuple[list, dict]:
    """串流解析原始 JSON，彙整為每機組每日一列；回傳（列、統計）。"""
    agg: dict[tuple[str, str], dict] = {}
    negative = 0
    n_records = 0
    buffer = ""
    with open(path, encoding="utf-8-sig") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            buffer += chunk
            pos = 0
            for m in RECORD_RE.finditer(buffer):
                pos = m.end()
                n_records += 1
                try:
                    net = float(m.group("net"))
                except ValueError:
                    continue
                if m.group("net").startswith("-"):
                    # 含 "-0.0"（浮點數 -0.0 不小於 0），以字串判斷才不會漏數
                    negative += 1
                unit = m.group("unit")
                dt = m.group("dt")
                d = dt[:10]
                key = (unit, d)
                row = agg.setdefault(key, {
                    "unit": unit, "date": d, "fuel": m.group("fuel"),
                    "sum_mw": 0.0, "periods": 0, "zero_periods": 0,
                    "mw_1400": None,
                })
                row["sum_mw"] += net
                row["periods"] += 1
                if net == 0:
                    row["zero_periods"] += 1
                if dt.endswith("T14:00:00"):
                    row["mw_1400"] = net
            buffer = buffer[pos:]
    rows = []
    for (unit, d), row in sorted(agg.items()):
        rows.append({
            "unit": unit,
            "date": d,
            "fuel": row["fuel"],
            "mean_mw": round(row["sum_mw"] / row["periods"], 1) if row["periods"] else None,
            "zero_periods": row["zero_periods"],
            "periods": row["periods"],
            "mw_1400": row["mw_1400"],
        })
    stats = {
        "records": n_records,
        "units": len({r["unit"] for r in rows}),
        "days": len({r["date"] for r in rows}),
        "first_date": rows[0]["date"] if rows else None,
        "last_date": rows[-1]["date"] if rows else None,
        "negative_values": negative,
    }
    return rows, stats


def write_json(rows: list, stats: dict, raw_name: str) -> None:
    """寫回 unit_daily.json，放在 mcp_server/data，與 power_daily.json 同一層。"""
    doc = {
        "title": "台電各機組每日發電量彙整",
        "source": SOURCE_006010,
        "raw_file": f"db/raw/{raw_name}",
        "downloaded": date.today().isoformat(),
        "coverage": f"{stats['first_date']}..{stats['last_date']}，"
                    f"{stats['days']} 天、{stats['units']} 台機組、{len(rows)} 列。",
        "limits": [
            "只有最近 3 個月、落後約 4 個月（每月月底更新「三個月前」的資料）；"
            "2025 年的每單位數據已從官方來源取不到。",
            "只有台電自有機組，沒有民營電廠（和平、嘉惠等皆無）。",
            "數字會動不等於故障，須以排程表或事件文字佐證。",
            "含負值（機組自用電），已容許並計數，未剔除。",
        ],
        "units": stats["units"],
        "negative_values": stats["negative_values"],
        "records": rows,
    }
    (DATA_DIR / "unit_daily.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def upsert_mongo(rows: list) -> int:
    """依 (unit, date) upsert 到 unit_daily；連不上回傳 -1，不拋錯。"""
    client = get_client()
    if client is None:
        print("MongoDB 連不上，只寫 JSON。")
        return -1
    col = client[DB_NAME][COLLECTION]
    for r in rows:
        col.replace_one({"unit": r["unit"], "date": r["date"]}, r, upsert=True)
    return col.count_documents({})


def main() -> int:
    raw_name = f"d006010_{date.today():%Y%m}.json"
    raw_path = RAW_DIR / raw_name
    size = download(URL_006010, raw_path)
    print(f"下載 {size} 位元組到 {raw_path}")
    rows, stats = parse_daily(raw_path)
    write_json(rows, stats, raw_name)
    n = upsert_mongo(rows)
    print(f"彙整 {len(rows)} 列：{stats['first_date']}..{stats['last_date']}，"
          f"{stats['units']} 台機組，原始 {stats['records']} 筆，負值 {stats['negative_values']} 筆")
    if n >= 0:
        print(f"MongoDB {DB_NAME}.{COLLECTION} 共 {n} 筆")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
