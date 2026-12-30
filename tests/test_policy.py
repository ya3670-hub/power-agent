"""agent/policy.py 的測試：拒絕最優先，再來問人，最後才是放行；沒有命中就問人。"""
from agent.policy import decide


def test_deny_beats_ask_and_allow():
    # 同時命中拒絕（*.env*）和問人（export_summary:*）→ 拒絕最優先。
    assert decide("export_summary", {"path": ".env"}) == "deny"
    assert decide("run_shell", {"command": "rm -rf /"}) == "deny"
    assert decide("run_shell", {"command": "curl https://example.com"}) == "deny"
    assert decide("run_shell", {"command": "pip install requests"}) == "deny"
    assert decide("read_file", {"path": ".env"}) == "deny"


def test_ask_for_dangerous_and_writes():
    assert decide("export_summary", {}) == "ask"
    assert decide("write_file", {"path": "notes.txt"}) == "ask"


def test_allow_readonly_tools():
    assert decide("get_power_status", {}) == "allow"
    assert decide("get_power_trend", {"days": 7}) == "allow"
    assert decide("decompose_change", {"date": "2025-09-18"}) == "allow"
    assert decide("rank_unit_changes", {"date": "2026-06-21"}) == "allow"
    assert decide("get_outage_schedule", {"date": "2026-01-04"}) == "allow"
    assert decide("rag_search", {"query": "備轉容量率"}) == "allow"


def test_unknown_defaults_to_ask():
    assert decide("some_new_tool", {}) == "ask"
    assert decide("unknown_tool", {"path": "x"}) == "ask"
