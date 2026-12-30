"""自建 Agent 迴圈（S1）：Plan–Execute–Verify。

模型只決定下一步；權限、上限、狀態、驗證都由 Harness 負責。
路由、組答案、檢查、工具分別在 router.py、answer.py、verify.py、tools/registry.py。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .policy import DANGEROUS_TOOLS, decide
from .router import llm_think, route
from .state import State
from .tools.confirm import require_confirm
from .tools.registry import default_tools
from .verify import verify

MAX_STEPS = 8

SYSTEM = """你是在台電供電變化歸因助手裡工作的 agent，工作區就是目前目錄。
做法：使用者指定一天，先用數字拆解（對上週同一天為主、前一天為次）看變化
落在哪裡，再查機組變動排名、停機排程與精選大事記找原因，最後給三段式回答。
回答固定三段，依序是：數據顯示／可能原因與出處／查不到的部分。
規則：只講台電公開資料裡有的數字並附來源；沒有來源的原因絕不寫進可能原因，
寫進查不到的部分並寫出未解釋的餘額；機組出力掉了不等於機組出事；
不保證是否停電，不給投資建議，不碰電網調度。
回答完成後，用一兩句話說明做了什麼，不要再呼叫工具。"""


@dataclass
class Limits:
    max_steps: int = 8       # 最多呼叫幾次模型（走幾步）
    max_cost: float = 0.10   # 美元上限（stub 模式沒有 LLM 花費，以 0 計）
    max_chars: int = 6000    # 工具結果最多回給模型幾個字（7 日趨勢約 2,300 字）


def system_prompt(ws: Path) -> str:
    """把 AGENTS.md 與 Skill 併入 system prompt。"""
    prompt = SYSTEM
    agents = ws / "AGENTS.md"
    if agents.exists():
        prompt += f"\n\n# 專案說明（AGENTS.md）\n{agents.read_text(encoding='utf-8')}"
    skill = ws / "agent" / "skills" / "power_guidance.md"
    if skill.exists():  # S3 改進點放在 Skill，缺檔時跳過，不影響迴圈
        prompt += f"\n\n# 電力問答規則（power_guidance.md）\n{skill.read_text(encoding='utf-8')}"
    return prompt


def compact(messages: list, keep: int = 6, limit: int = 200) -> None:
    """Context 壓縮：較舊的工具結果只留開頭。"""
    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    if len(tool_msgs) <= keep:
        return
    for m in tool_msgs[:-keep]:
        if len(m.get("content", "")) > limit:
            m["content"] = m["content"][:limit] + "…（已壓縮，只留開頭）"


class Harness:
    """Harness：模型只決定下一步；權限、上限、狀態、驗證都由這裡負責。"""

    def __init__(self, tools: dict | None = None, approve: str = "never",
                 rules: dict | None = None, limits: Limits | None = None,
                 state_path: str | None = None, log=print):
        self.tools = dict(tools) if tools is not None else default_tools()
        self.approve = approve
        self.rules = rules
        self.limits = limits or Limits()
        self.state_path = Path(state_path) if state_path else None
        self.log = log
        self.trace_path = self.state_path.with_suffix(".trace.jsonl") if self.state_path else None
        if self.state_path:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.answer = ""      # 最終答案（done / needs_human / max_steps 時才有）
        self.cost = 0.0       # 目前花費（stub 模式沒有 LLM 花費，以 0 計）
        self.tokens = 0
        self._observations: list = []  # 跑過的工具紀錄：(工具名稱, 結果文字)
        self._draft = ""      # 規劃者交來的草稿答案，等 Harness 檢查
        self._ask_note = ""   # 上一次問人時的結果說明（trace 用）

    def new_state(self, task: str) -> State:
        """開新狀態：system prompt + 使用者問題。"""
        ws = Path(__file__).resolve().parent.parent
        messages = [{"role": "system", "content": system_prompt(ws)},
                    {"role": "user", "content": task}]
        return State(question=task, messages=messages)

    def run(self, s: State) -> State:
        """主迴圈：跑到完成、到上限或需要人工確認為止。"""
        while s.status == "running":
            if s.steps >= self.limits.max_steps:
                s.status = "max_steps"
            elif self.cost >= self.limits.max_cost:
                s.status = "max_cost"
            else:
                self.step(s)
            self._save(s)  # 每一步都存檔：隨時可以中斷、續跑
        if s.status == "max_steps":
            self.answer = self._draft or "目前還沒有通過驗證的答案，請提高步數上限後再試一次。"
        self._save(s)  # 收尾也存檔：結束狀態（done / max_steps / needs_human）要寫進檔案，續跑才判得準
        self.log(f"結束：{s.status}｜步數 {s.steps}｜tokens {self.tokens}｜${self.cost:.4f}")
        self._log_run(s)  # 跑完寫一筆執行日誌進 MongoDB（連不上也不影響）
        return s

    def _log_run(self, s: State) -> None:
        """把這次執行寫進 agent_logs；Mongo 連不上就跳過。"""
        try:
            from db.mongo import log_run
        except Exception:
            return
        tools = [t.get("tool") for t in s.trace if t.get("tool")]
        log_run({"question": s.question, "tools": tools, "steps": s.steps,
                 "status": s.status, "answer": self.answer[:200]})

    def step(self, s: State) -> None:
        """跑一步：規劃 → 執行 → 沒工具可呼叫時檢查草稿。"""
        calls = self.think(s)  # 規劃：問模型（或路由器）下一步
        record: dict = {"step": s.steps, "tools": []}
        for c in calls:  # 執行：權限 → 工具 → 結果放回 context
            verdict, result = self.execute(c["tool"], dict(c.get("args") or {}))
            record["tools"].append({"name": c["tool"], "args": c.get("args") or {},
                                    "verdict": verdict, "result": result[:200]})
            if verdict == "ask":
                # 需要人工確認：停下來等人工，不要繼續跑。
                s.trace.append({"step": s.steps, "tool": c["tool"], "args": c.get("args") or {},
                                "verdict": "ask",
                                "result_start": self._ask_note or "needs human confirmation"})
                self.answer = result
                s.status = "needs_human"
                self._write_trace(record)
                self._save(s)  # 問人也存檔：續跑從這裡繼續
                return
            s.messages.append({"role": "tool", "content": result})
            self._observations.append((c["tool"], result))
            s.trace.append({"step": s.steps, "tool": c["tool"], "args": c.get("args") or {},
                            "verdict": verdict, "result_start": result[:200]})
        if not calls:  # 沒工具可呼叫：Harness 自己檢查草稿，不相信自我宣告
            ok, reason = verify(self._draft, s.question)
            record["verify"] = "PASS" if ok else f"FAIL: {reason}"
            s.trace.append({"step": s.steps, "tool": None, "args": {},
                            "verdict": "verify",
                            "result_start": "PASS" if ok else f"FAIL: {reason}"})
            if ok:
                self.answer = self._draft
                s.status = "done"
            else:
                s.messages.append({"role": "user",
                                   "content": f"驗證沒有通過，請繼續修正：{reason}"})
        self._write_trace(record)  # 每一步都留軌跡，供除錯與評估
        self._save(s)  # 每一步都存檔：編排器直接推 step() 時也要存，續跑才有狀態可讀

    def think(self, s: State) -> list:
        """規劃：先問 LLM hook，沒金鑰時改用確定性路由器。"""
        compact(s.messages)
        plan = llm_think(s.question, s.messages)
        if plan is None:
            plan = route(s.question, self._observations)
        s.steps += 1
        if plan.get("tool") is None:
            self._draft = plan.get("answer", "")
            s.messages.append({"role": "assistant", "content": self._draft})
            return []
        return [{"id": f"call-{s.steps}", "tool": plan["tool"],
                 "args": dict(plan.get("args") or {})}]

    def execute(self, name: str, args: dict) -> tuple[str, str]:
        """執行一個工具：先過權限，拒絕就不跑，問人的先問人。"""
        if "_error" in args:
            return "invalid", args["_error"]
        verdict = decide(name, args, self.rules)
        if name in DANGEROUS_TOOLS and verdict == "allow":
            verdict = "ask"  # 危險工具永遠要先問人，就算規則會放行也一樣
        if verdict == "ask":
            verdict = self.ask_human(name, args)
        self.log(f"  [{verdict}] {name}:{json.dumps(args, ensure_ascii=False)[:80]}")
        if verdict == "deny":
            return verdict, f"錯誤：工具 {name} 被權限規則拒絕（deny），請換一個做法。"
        if verdict == "ask":
            return verdict, "這個動作需要人工確認，請由人確認後再執行。"
        return verdict, self._call_tool(name, args)

    def ask_human(self, name: str, args: dict) -> str:
        """問人：auto 放行；never 停下來等人工（回傳 "ask"，狀態設 needs_human）。"""
        try:
            confirmed = require_confirm(name)
        except Exception:
            confirmed = False
        if confirmed:
            return "allow"
        self._ask_note = "human declined"
        return "ask"

    def _call_tool(self, name: str, args: dict) -> str:
        """真的呼叫工具：出錯時回傳錯誤給規劃者修正，不讓迴圈當掉。"""
        fn = self.tools.get(name)
        if fn is None:
            return f"錯誤：沒有 {name} 這個工具"
        try:
            result = fn(**args)
        except Exception as e:  # noqa: BLE001 -- 工具錯誤是觀察結果，會回傳給規劃者
            return f"錯誤：{type(e).__name__}: {e}"
        if isinstance(result, str):
            text = result
        else:
            try:
                text = json.dumps(result, ensure_ascii=False)
            except (TypeError, ValueError):
                text = str(result)
        if len(text) <= self.limits.max_chars:
            return text
        return text[: self.limits.max_chars] + f"\n…（已截斷，只留前 {self.limits.max_chars} 字）"

    def _save(self, s: State) -> None:
        if self.state_path:
            s.save(str(self.state_path))

    def _write_trace(self, record: dict) -> None:
        if not self.trace_path:
            return
        with self.trace_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_loop(user_question: str, tools: dict | None = None,
             approve: str = "never", state_path: str | None = None,
             max_steps: int = MAX_STEPS) -> dict:
    """Plan–Execute–Verify 迴圈（相容舊入口）。回傳 {"answer", "trace", "steps", "status"}。

    approve："never"（預設，判為問人的工具會停下來等人工）、"ask"（問人）、"auto"（直接執行；只適用拋棄式工作區）。
    """
    harness = Harness(tools=tools, approve=approve,
                      limits=Limits(max_steps=max_steps), state_path=state_path,
                      log=lambda *a, **k: None)  # 預設不印過程，app/main.py 自己印 trace
    state = harness.new_state(user_question)
    harness.run(state)
    return {"answer": harness.answer, "trace": state.trace,
            "steps": state.steps, "status": state.status}
