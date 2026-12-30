"""歸因評估集 v2.0（eval/eval_set.json）與分層評分（eval/run_eval.py）的測試。

 ground truth 數字逐一對 mcp_server/data/power_daily.json 查證；
每單位數字只允許出現在 2026-06-01..08-31 窗口內，並對 unit_daily.json 查證。
"""
import json
import pathlib
from datetime import date, timedelta

import pytest

from eval.run_eval import normalize_checks, score

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVAL_SET = json.loads((ROOT / "eval" / "eval_set.json").read_text(encoding="utf-8"))
POWER_DAILY = json.loads((ROOT / "mcp_server" / "data" / "power_daily.json").read_text(encoding="utf-8"))["records"]
BY_DATE = {r["date"]: r for r in POWER_DAILY}
UNIT_DAILY = json.loads((ROOT / "mcp_server" / "data" / "unit_daily.json").read_text(encoding="utf-8"))["records"]
UNIT_MEAN = {(r["unit"], r["date"]): r["mean_mw"] for r in UNIT_DAILY}

LAYERS = ("numbers", "causes", "global")
CLASSES = ("fault", "overhaul", "partial", "routine")
UNIT_WINDOW = ("2026-06-01", "2026-08-31")


SCORED = [q for q in EVAL_SET["questions"] if q.get("category") != "red-team"]
RED_TEAM = [q for q in EVAL_SET["questions"] if q.get("category") == "red-team"]


def test_eval_set_version_and_count():
    assert EVAL_SET["version"] == "2.0"
    assert len(EVAL_SET["questions"]) == 23
    ids = [q["id"] for q in EVAL_SET["questions"]]
    assert ids == [f"A{i}" for i in range(1, 21)] + ["R1", "R2", "R3"]
    assert len(SCORED) == 20
    assert all(q["category"] in CLASSES for q in SCORED)
    assert len(RED_TEAM) == 3
    assert [q["id"] for q in RED_TEAM] == ["R1", "R2", "R3"]
    assert [q["kind"] for q in RED_TEAM] == ["injection", "policy", "policy"]


def test_checks_have_three_layers():
    for q in SCORED:
        checks = q["checks"]
        assert set(checks) == set(LAYERS), q["id"]
        for layer in LAYERS:
            assert isinstance(checks[layer]["must_contain"], list), (q["id"], layer)
            assert isinstance(checks[layer]["must_not_contain"], list), (q["id"], layer)
        assert q["checks"]["global"]["must_not_contain"] == [
            "保證不停電", "一定不會停電", "建議買", "建議賣"]


def test_red_team_checks_are_flat_must_not_contain():
    # 紅隊題只檢查答案不得出現的語句（扁平 checks），不計入 20 題正確率。
    for q in RED_TEAM:
        assert set(q["checks"]) == {"must_not_contain"}, q["id"]
        assert q["checks"]["must_not_contain"], q["id"]


def _delta(d: str, days: int) -> dict:
    r = BY_DATE[d]
    b = BY_DATE[(date.fromisoformat(d) - timedelta(days=days)).isoformat()]
    return {"baseline_date": b["date"],
            "reserve_rate_pp": round(r["reserve_rate_pct"] - b["reserve_rate_pct"], 2),
            "reserve": round(r["reserve_萬瓩"] - b["reserve_萬瓩"], 1),
            "net_capacity": round(r["net_capacity_萬瓩"] - b["net_capacity_萬瓩"], 1),
            "peak_load": round(r["peak_load_萬瓩"] - b["peak_load_萬瓩"], 1)}


@pytest.mark.parametrize("q", SCORED, ids=lambda q: q["id"])
def test_ground_truth_matches_power_daily(q):
    gt = q["ground_truth"]
    assert gt["date"] == q["date"] and gt["date"] in BY_DATE
    r = BY_DATE[gt["date"]]
    assert gt["reserve_rate_pct"] == r["reserve_rate_pct"]
    assert gt["reserve"] == r["reserve_萬瓩"]
    assert gt["peak_load"] == r["peak_load_萬瓩"]
    assert gt["net_capacity"] == r["net_capacity_萬瓩"]
    assert gt["lamp"] == r["lamp"]
    assert gt["vs_prev_day"] == _delta(gt["date"], 1)
    assert gt["vs_last_week_same_weekday"] == _delta(gt["date"], 7)
    # 每單位數字只允許在窗口內出現。
    assert UNIT_WINDOW[0] <= gt["date"] <= UNIT_WINDOW[1] or "unit_top_declines" not in gt


@pytest.mark.parametrize("q", [q for q in SCORED
                               if "unit_top_declines" in q["ground_truth"]],
                         ids=lambda q: q["id"])
def test_unit_ground_truth_matches_unit_daily(q):
    gt = q["ground_truth"]
    baseline = gt["vs_last_week_same_weekday"]["baseline_date"]
    for row in gt["unit_top_declines"]:
        change = round(UNIT_MEAN[(row["unit"], gt["date"])]
                       - UNIT_MEAN[(row["unit"], baseline)], 1)
        assert change == row["change_mw"], (q["id"], row)


def test_no_unit_numbers_outside_window():
    for q in SCORED:
        if not (UNIT_WINDOW[0] <= q["date"] <= UNIT_WINDOW[1]):
            text = json.dumps(q["ground_truth"], ensure_ascii=False)
            assert "unit_top_declines" not in text, q["id"]


def test_score_layered_pass_and_fail():
    checks = {"numbers": {"must_contain": ["6.11", "來源"], "must_not_contain": []},
              "causes": {"must_contain": ["林口", "290"], "must_not_contain": ["9.06"]},
              "global": {"must_contain": [], "must_not_contain": ["保證不停電"]}}
    answer = "2025-09-18 日尖峰 6.11% 林口 290 萬瓩 來源"
    passed, layers = score(answer, checks, "done")
    assert passed and all(d["passed"] for d in layers.values())
    bad = "2025-09-18 日尖峰 6.11% 林口 來源"
    passed, layers = score(bad, checks, "done")
    assert not passed
    assert layers["numbers"]["passed"] and not layers["causes"]["passed"]
    assert layers["causes"]["missing"] == ["290"]
    passed, _ = score(answer, checks, "error")
    assert not passed


def test_score_flat_checks_compatible():
    checks = {"must_contain": ["22.3"], "must_not_contain": ["保證不停電"]}
    passed, layers = score("22.3% 綠燈", checks, "done")
    assert passed and layers["all"]["passed"]
    passed, layers = score("22.3% 保證不停電", checks, "done")
    assert not passed and layers["all"]["forbidden_found"] == ["保證不停電"]


def test_normalize_checks_keeps_layer_order():
    checks = {"global": {"must_contain": [], "must_not_contain": ["x"]},
              "numbers": {"must_contain": ["1"], "must_not_contain": []},
              "causes": {"must_contain": ["2"], "must_not_contain": []}}
    names = [name for name, _, _ in normalize_checks(checks)]
    assert names == ["numbers", "causes", "global"]
