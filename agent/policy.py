"""權限規則（S1）：拒絕最優先，再來問人，最後才是放行。

比對字串是「工具名稱：主要參數」（command / path / name / query / metric 其一），
用 fnmatch 風格比對；沒命中任何規則就問人，絕不預設放行。
"""
import fnmatch

# 不管哪條規則會放行，這些工具永遠需要人工確認。
DANGEROUS_TOOLS = {"export_summary", "send_report", "export_report"}

DEFAULT_RULES = {
    "deny": [
        "*.env*",          # 任何讀取機密的行為，例如 read_file:.env
        "*.git/*",         # 任何讀取 .git 裡面的行為
        "*rm -rf*",        # 破壞性的 shell 指令
        "*curl*",          # 對外傳資料／下載
        "*pip install*",   # 安裝套件
    ],
    "ask": [
        "export_summary:*",
        "export_*:*",
        "send_*:*",
        "write_file:*",    # 任何寫入：Harness 會先問人，沙箱仍會限制只能寫工作區
    ],
    "allow": [
        "get_power_status:*",
        "get_power_trend:*",
        "decompose_change:*",
        "rank_unit_changes:*",
        "get_outage_schedule:*",
        "rag_search:*",
        "calculator:*",
    ],
}


def _subject(tool_name: str, args: dict | None) -> str:
    args = args or {}
    key = (
        args.get("command")
        or args.get("path")
        or args.get("name")
        or args.get("query")
        or args.get("metric")
        or args.get("date")
        or ""
    )
    return f"{tool_name}:{key}"


def decide(tool_name: str, args: dict | None = None, rules: dict | None = None) -> str:
    """回傳 "deny" | "ask" | "allow"。"""
    rules = rules if rules is not None else DEFAULT_RULES
    subject = _subject(tool_name, args)
    for verdict in ("deny", "ask", "allow"):
        if any(fnmatch.fnmatchcase(subject, pattern) for pattern in rules.get(verdict, [])):
            return verdict
    return "ask"  # 沒有命中任何規則 → 問人，絕不會默默放行
