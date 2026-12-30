"""命令列入口：問一個問題，走完整 Agent 迴圈，印出答案與執行軌跡。

用法：uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"
正常執行會把狀態寫進 state/agent.json（--state 可改路徑），供 --resume 續跑。
續跑：uv run python -m app.main --resume
"""
import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from agent.secrets import load_secrets

load_dotenv()  # 本機跑時讀專案根目錄的 .env（金鑰、端點、模型）
load_secrets()  # 正式環境改用 /run/secrets/* 檔案（X_FILE → X）

from agent.orchestrator import run  # noqa: E402  # .env 先讀，模組在 import 時讀環境變數
from agent.state import State  # noqa: E402

DEFAULT_STATE = "state/agent.json"
DEFAULT_QUESTION = "2025-09-18 備轉為什麼這麼低？"


def _resume(state_path: str, max_steps: int, tools: dict | None = None) -> tuple[dict | None, int]:
    """讀狀態檔繼續跑：沒狀態檔就說明原因，不偷偷重跑；上次已完成就不用續跑。

    續跑走與正常執行同一條編排器路徑（資料 → 分析 → 報告），不是只跑共用迴圈。
    """
    path = Path(state_path)
    if not path.exists():
        print(f"找不到狀態檔 {state_path}：沒有可續跑的執行，請先跑一次再用 --resume。")
        return None, 1
    try:
        state = State.load(str(path))
    except (OSError, ValueError) as e:  # 狀態檔壞掉：說明原因，不拿壞狀態跑
        print(f"狀態檔 {state_path} 讀不出來（{type(e).__name__}: {e}），請刪掉重跑。")
        return None, 1
    if state.status == "done":
        print(f"上次執行已經完成（{state.steps} 步），不用續跑。")
        return None, 0
    state.status = "running"  # 上次因上限或中斷停下：繼續做
    result = run(state.question, state_path=str(path), max_steps=max_steps,
                 state=state, tools=tools)
    return result, 0


def _print_result(result: dict) -> None:
    """印答案與執行軌跡（新跑與續跑同一格式）。"""
    print(result["answer"])
    print()
    print(f"--- trace ({result['steps']} steps, status: {result['status']}) ---")
    for entry in result["trace"]:
        print(f"step {entry['step']}: [{entry.get('worker', '-')}] {entry.get('tool')} -> "
              f"{entry.get('verdict')} | {str(entry.get('result_start', ''))[:80]}")


def main() -> int:
    ap = argparse.ArgumentParser(description="台電供電變化歸因助手：問一個問題，走完整迴圈。")
    ap.add_argument("question", nargs="?", default=None)
    ap.add_argument("--resume", action="store_true", help="從狀態檔接著做，不重跑")
    ap.add_argument("--state", default=DEFAULT_STATE, help="狀態檔路徑")
    ap.add_argument("--max-steps", type=int, default=8, help="步數上限（續跑時可調高）")
    args = ap.parse_args()
    if args.resume:
        result, code = _resume(args.state, args.max_steps)
        if result is not None:
            _print_result(result)
        return code
    # 正常執行也寫狀態檔（--state 預設 state/agent.json）：中斷或到步數上限後
    # 才能用 --resume 從同一條編排器路徑繼續。
    result = run(args.question or DEFAULT_QUESTION,
                 state_path=args.state, max_steps=args.max_steps)
    _print_result(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
