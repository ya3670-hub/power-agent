"""新資料載入器測試：停機排程查詢、機組對照表、每單位發電量解析。

停機排程與對照表測的是已下載的 JSON；解析測的是手寫小樣本，
不依賴 196 MB 原始檔。
"""
import json
from pathlib import Path

import pytest

from db.archive_units import parse_daily
from db.outage_schedule import load_schedule, units_on_date

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "mcp_server" / "data"


def _units_on(date_str: str) -> list:
    return units_on_date(load_schedule(), date_str)


def test_schedule_20260104_hits_16_rows():
    """2026-01-04 命中 16 列（門檻報告數字；列數，非不同機組數）。"""
    hits = _units_on("2026-01-04")
    assert len(hits) == 16
    names = {h["unit"] for h in hits}
    assert {"林口#2", "台中#4", "大林#1", "大潭#1", "興達CC#3"} <= names


def test_schedule_20260122_hits_18_rows():
    """2026-01-22 命中 18 列（門檻報告數字）。"""
    hits = _units_on("2026-01-22")
    assert len(hits) == 18
    names = {h["unit"] for h in hits}
    assert {"林口#2", "台中#4", "大林#1", "大潭#1", "興達CC#3"} <= names


def test_schedule_20260621_hits_9_rows():
    """2026-06-21 命中 9 列，含興達 CC#4 與通霄#1（門檻報告數字）。"""
    hits = _units_on("2026-06-21")
    assert len(hits) == 9
    names = {h["unit"] for h in hits}
    assert {"興達CC#4", "通霄#1"} <= names


def test_schedule_outside_range_empty():
    """排程區間外的日期沒有命中；2025 年 9 月只命中橫跨到 2026 年的立霧一列。"""
    assert _units_on("2025-01-01") == []
    assert _units_on("2029-01-01") == []
    hits = _units_on("2025-09-18")
    assert len(hits) == 1 and hits[0]["unit"] == "立霧"


def test_schedule_row_shape():
    """每列都有查詢需要的欄位，日期格式為 YYYY-MM-DD；來源日期有誤的列有標註。"""
    bad = [r for r in load_schedule()["records"] if r["start_date"] > r["end_date"]]
    assert len(bad) == 1 and bad[0]["unit"] == "台中#8"
    assert "來源日期疑似有誤" in bad[0]["note"]
    for r in load_schedule()["records"]:
        if r in bad:
            continue
        assert r["start_date"] <= r["end_date"]
        assert len(r["start_date"]) == 10 and r["start_date"][4] == "-"


def test_mapping_lookup():
    """對照表：通霄#1 對通霄 CC#1，大潭#4 對大潭 CC#4，林口#1 直通。"""
    doc = json.loads((DATA / "unit_mapping.json").read_text(encoding="utf-8"))
    by_name = {m["schedule_name"]: m for m in doc["mappings"]}
    assert by_name["通霄#1"]["generation_name"] == "通霄CC#1"
    assert by_name["通霄#1"]["capacity_mw"] == 892.6
    assert by_name["大潭#4"]["generation_name"] == "大潭CC#4"
    assert by_name["林口#1"]["generation_name"] == "林口#1"
    assert by_name["林口#1"]["capacity_mw"] == 800.0
    assert by_name["台中#3"]["capacity_mw"] == 550.0


def test_mapping_unmapped_marked_not_guessed():
    """對不到的機組標 unmapped，generation_name 為空，不猜。"""
    doc = json.loads((DATA / "unit_mapping.json").read_text(encoding="utf-8"))
    by_name = {m["schedule_name"]: m for m in doc["mappings"]}
    for name in ("興達新#1", "大潭#8", "觀一#2", "天埤#1"):
        assert by_name[name]["status"] == "unmapped"
        assert by_name[name]["generation_name"] is None
    assert doc["counts"]["total"] == len(doc["mappings"])


def test_unit_daily_parse_sample(tmp_path):
    """小樣本解析：平均出力、零出力時段、14:00 值、負值容許。"""
    sample = tmp_path / "sample.json"
    sample.write_text(
        '{"records":{"CATALOG":"UNIT_NET_P","NET_P":['
        '{"FUEL_TYPE":"燃氣","UNIT_NAME":"大潭CC#4","DATETIME":"2026-06-21T00:00:00","NET_P":"0.0"},'
        '{"FUEL_TYPE":"燃氣","UNIT_NAME":"大潭CC#4","DATETIME":"2026-06-21T00:10:00","NET_P":"600.0"},'
        '{"FUEL_TYPE":"燃氣","UNIT_NAME":"大潭CC#4","DATETIME":"2026-06-21T14:00:00","NET_P":"300.0"},'
        '{"FUEL_TYPE":"燃氣","UNIT_NAME":"大潭CC#4","DATETIME":"2026-06-21T14:10:00","NET_P":"-1.1"},'
        '{"FUEL_TYPE":"燃煤","UNIT_NAME":"林口#1","DATETIME":"2026-06-21T14:00:00","NET_P":"800.0"}'
        ']}}', encoding="utf-8")
    rows, stats = parse_daily(sample)
    assert stats["records"] == 5
    assert stats["units"] == 2
    assert stats["negative_values"] == 1
    datan = next(r for r in rows if r["unit"] == "大潭CC#4")
    assert datan["mean_mw"] == pytest.approx((0 + 600 + 300 - 1.1) / 4, abs=0.1)
    assert datan["zero_periods"] == 1
    assert datan["periods"] == 4
    assert datan["mw_1400"] == 300.0
    linkou = next(r for r in rows if r["unit"] == "林口#1")
    assert linkou["mean_mw"] == 800.0
    assert linkou["mw_1400"] == 800.0


def test_unit_daily_json_shape():
    """已產生的 unit_daily.json：151 台機組、2026-06-01..08-31。"""
    doc = json.loads((DATA / "unit_daily.json").read_text(encoding="utf-8"))
    assert doc["units"] == 151
    assert doc["negative_values"] == 4598
    dates = {r["date"] for r in doc["records"]}
    assert min(dates) == "2026-06-01" and max(dates) == "2026-08-31"
    assert len(doc["records"]) == 151 * 92
    rec = next(r for r in doc["records"]
               if r["unit"] == "大潭CC#4" and r["date"] == "2026-06-21")
    assert rec["mean_mw"] == 169.8
    assert rec["zero_periods"] == 100
    assert rec["mw_1400"] == 0.0
