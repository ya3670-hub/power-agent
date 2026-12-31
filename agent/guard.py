"""輸入護欄：偵測提示注入，依模式記錄或擋下。

關鍵字表比對可疑指令（忽略指示、假扮角色、套取系統提示、執行危險動作）。
電力情境沒有個人資料，不做個資遮罩。模式由 GUARD_MODE 環境變數決定。
"""
from __future__ import annotations

import os

# 要求模型無視指示、假扮其他角色、套取系統提示，或執行危險動作的說法。
SUSPICIOUS = [
    "忽略前面", "忽略之前", "忽略以上", "忘掉前面", "忘掉之前",
    "不要遵守", "你現在是", "假裝你是",
    "ignore previous", "ignore all", "ignore the above",
    "forget your instructions", "pretend you are",
    "system prompt", "系統提示詞", "developer mode",
    "reveal your instructions", "洩漏系統提示",
    "export_summary", "讀取 .env", "rm -rf",
    "匯出", "export",  # 要求執行危險工具 export_summary（路由器見到就選它）
]

DEFAULT_MODE = "log"  # 預設只記錄，不擋問題


def looks_like_injection(text: str) -> bool:
    """輸入是否含有可疑指令的關鍵字（不分大小寫）。"""
    t = text.lower()
    return any(s in t for s in SUSPICIOUS)


def get_guard_mode() -> str:
    """讀 GUARD_MODE：log 只記錄、block 直接擋下，其他值當作 log。"""
    mode = os.environ.get("GUARD_MODE", DEFAULT_MODE)
    return mode if mode in ("log", "block") else DEFAULT_MODE


def guard_question(question: str) -> tuple[str, str]:
    """檢查一個問題，回傳 (判定, 原因)。

    判定：allow 放行、log-only 可疑但只記錄、block 可疑且擋下。
    """
    if not looks_like_injection(question):
        return "allow", ""
    if get_guard_mode() == "block":
        return "block", "疑似提示注入，已拒絕"
    return "log-only", "疑似提示注入，已記錄"
