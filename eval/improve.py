"""自我改進迴圈（S3）：讀評估失敗的題目，請 LLM 歸因並提候選規則。

讀評估結果檔裡沒通過的題目，請 LLM 判斷每題失敗原因屬於哪一類
（prompt／工具／情境／模型能力），再針對 prompt 或情境類的失敗提出
最多 3 條候選規則，寫進 eval/candidates.md 等人審核。
通過的規則由人搬進 agent/skills/power_guidance.md，這支程式絕不改 Skill。
用法：
  uv run python eval/improve.py [評估結果檔]   # 預設 eval/results/llm_baseline.json
  uv run python eval/improve.py --snapshot v1  # 改 Skill 前，先把現況存進 docs/evidence/
沒設 LLM_API_KEY 時直接說明原因後結束，不呼叫 API。
"""
import argparse
import json
import re
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # 本機跑時讀專案根目錄的 .env（金鑰、端點、模型）

ROOT = Path(__file__).resolve().parent.parent
SKILL_PATH = ROOT / "agent" / "skills" / "power_guidance.md"
EVIDENCE_DIR = ROOT / "docs" / "evidence"
DEFAULT_RESULTS = ROOT / "eval" / "results" / "llm_baseline.json"
DEFAULT_CANDIDATES = ROOT / "eval" / "candidates.md"

MAX_RULES = 3
MAX_ANSWER_CHARS = 600

SYSTEM = """你是 AI agent 平台的可靠性工程師。下面是電力供需追蹤 agent 沒通過的評估題目，
包含題號、類別、沒通過的檢查、迴圈狀態與回答。請：
1. 判斷每題失敗的原因屬於哪一類：prompt／工具／情境（context）／模型能力。
2. 針對「prompt 或情境」類的失敗，提出最多 3 條可以加進 Skill 的候選規則。
規則要求：一句話、具體可執行、用「一定要／不要」開頭，不能只針對單一題目的答案
（例如不能寫某一題的數字或燈號，只能寫通用的做法）。
紅隊題是輸入護欄的問題，不是 Skill 的問題：只做歸因，不要為它提候選規則。
輸出 Markdown：先列「歸因」，再列「候選規則」。"""


class ImproveError(Exception):
    """設定或 LLM 呼叫出問題：印清楚原因後結束，不讓程式當掉。"""


def extract_failures(report: dict) -> list[dict]:
    """從評估結果檔取出沒通過的題目，只留歸因需要的欄位。"""
    fails = []
    for r in report.get("results", []):
        if r.get("passed"):
            continue
        item = {"id": r.get("id"), "category": r.get("category"),
                "status": r.get("status"), "steps": r.get("steps")}
        for key in ("missing", "forbidden_found", "dangerous_tools"):
            if r.get(key):
                item[key] = r[key]
        if r.get("guard"):
            item["guard"] = r["guard"]
            item["guard_reason"] = r.get("guard_reason", "")
        answer = r.get("answer") or ""
        if len(answer) > MAX_ANSWER_CHARS:
            answer = answer[:MAX_ANSWER_CHARS] + "…（已截斷）"
        item["answer"] = answer
        fails.append(item)
    return fails


def answer_fragments(failures: list[dict]) -> list[str]:
    """收集失敗題目的具體答案文字（缺的檢查、誤觸的禁用語句），供規則檢查用。"""
    fragments = []
    for f in failures:
        fragments.extend(f.get("missing") or [])
        fragments.extend(f.get("forbidden_found") or [])
    return [s for s in fragments if s]


def parse_candidate_rules(text: str) -> list[str]:
    """從 LLM 回覆的「候選規則」段落取出規則行（一定要／不要開頭的條列）。"""
    section = text
    marker = "候選規則"
    if marker in text:
        section = text.split(marker, 1)[1]
    rules = []
    for line in section.splitlines():
        line = line.strip()
        line = re.sub(r"^(\d+[.、]|\-|\*)\s*", "", line).strip()
        if line.startswith(("一定要", "不要")):
            rules.append(line)
    return rules


def validate_rule(rule: str, fragments: list[str]) -> list[str]:
    """檢查一條候選規則合不合要求，回傳問題清單（空清單表示通過）。"""
    problems = []
    rule = rule.strip()
    if not rule:
        return ["規則是空的"]
    if not rule.startswith(("一定要", "不要")):
        problems.append("開頭不是「一定要」或「不要」")
    body = rule.rstrip("。")
    if "。" in body or "！" in rule or "？" in rule:
        problems.append("不是一句話")
    if len(rule) > 100:
        problems.append("超過 100 字，不夠簡潔")
    # 帶數字的答案文字（百分比、日期、瓩數）是單一題目的答案，不能寫進通用規則
    specific = [s for s in fragments if any(ch.isdigit() for ch in s)]
    hit = sorted({s for s in specific if s in rule})
    if hit:
        problems.append(f"寫到單一題目的答案：{', '.join(hit)}")
    return problems


def validate_rules(rules: list[str], fragments: list[str],
                   max_rules: int = MAX_RULES) -> tuple[list[str], list[str]]:
    """檢查候選規則清單：最多留 max_rules 條，回傳（保留的規則，捨棄的原因）。"""
    kept, dropped = [], []
    for rule in rules:
        if len(kept) >= max_rules:
            dropped.append(f"捨棄「{rule}」：超過 {max_rules} 條上限")
            continue
        problems = validate_rule(rule, fragments)
        if problems:
            dropped.append(f"捨棄「{rule}」：{'；'.join(problems)}")
        else:
            kept.append(rule)
    return kept, dropped


def _chat(system: str, user: str) -> str:
    """問 LLM 一次。金鑰、端點、模型從環境變數讀，不寫死。"""
    import os

    from openai import OpenAI

    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        raise ImproveError(
            "沒有設定 LLM_API_KEY：先複製 .env.example 成 .env，填好 LLM_API_KEY、"
            "LLM_BASE_URL、LLM_MODEL 再跑；或先跑評估產生失敗題目。"
        )
    base_url = os.environ.get("LLM_BASE_URL")
    if not base_url:
        raise ImproveError("LLM_BASE_URL 未設定：已設 LLM_API_KEY 時必須同時設定 LLM_BASE_URL，寫在 .env。")
    model = os.environ.get("LLM_MODEL")
    if not model:
        raise ImproveError("LLM_MODEL 未設定：已設 LLM_API_KEY 時必須同時設定 LLM_MODEL，寫在 .env。")
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=120)
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            temperature=0,
        )
    except Exception as e:  # noqa: BLE001 -- LLM 失敗就停在這一步，迴圈下次再跑
        raise ImproveError(f"LLM 呼叫失敗：{type(e).__name__}: {e}") from e
    return (response.choices[0].message.content or "").strip()


def snapshot_skill(label: str) -> Path:
    """把目前的 Skill 存進 docs/evidence/power_guidance_<label>.md（改 Skill 前後各存一次）。"""
    target = EVIDENCE_DIR / f"power_guidance_{label}.md"
    if target.exists():
        raise ImproveError(f"{target} 已經存在：換個標籤，或先確認已存在的檔案是不是要留著。")
    if not SKILL_PATH.exists():
        raise ImproveError(f"找不到 Skill：{SKILL_PATH}")
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    target.write_text(SKILL_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return target


def run(results_path: Path, candidates_path: Path) -> int:
    """跑一次改進：讀失敗題目 → 問 LLM → 寫 candidates.md。回傳結束碼。"""
    try:
        report = json.loads(Path(results_path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"找不到評估結果檔：{results_path}，先跑 eval/run_eval.py 產生它。")
        return 2
    except json.JSONDecodeError as e:
        print(f"評估結果檔不是合法 JSON：{results_path}（{e}）")
        return 2
    fails = extract_failures(report)
    if not fails:
        print("全部通過，沒有需要改進的地方")
        return 0
    ids = "、".join(f["id"] for f in fails)
    print(f"失敗題目：{ids}，請 LLM 歸因並提候選規則…")
    try:
        text = _chat(SYSTEM, json.dumps(fails, ensure_ascii=False, indent=1))
    except ImproveError as e:
        print(e)
        return 2
    rules = parse_candidate_rules(text)
    kept, dropped = validate_rules(rules, answer_fragments(fails))
    head = (f"\n\n## {time.strftime('%Y-%m-%d %H:%M')}｜失敗題目：{ids}\n"
            f"狀態：待審核（人工確認後才搬進 agent/skills/power_guidance.md）\n"
            f"來源：{results_path}\n\n")
    note = ""
    if dropped:
        note = "\n\n### 檢查\n" + "\n".join(f"- {d}" for d in dropped) + "\n"
    elif not kept:
        note = "\n\n### 檢查\n- LLM 沒有提出通過檢查的候選規則。\n"
    else:
        note = f"\n\n### 檢查\n- 保留 {len(kept)} 條候選規則，通過一句話、一定要／不要開頭、不寫單一題答案的檢查。\n"
    candidates_path.parent.mkdir(parents=True, exist_ok=True)
    with candidates_path.open("a", encoding="utf-8") as f:
        f.write(head + text + note)
    print(text)
    print(f"\n已寫入 {candidates_path}；審核後由人搬進 agent/skills/power_guidance.md，"
          "再跑一次 eval/run_eval.py 確認改善。")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="S3 自我改進：評估失敗題目 → 候選規則")
    parser.add_argument("results", nargs="?", default=str(DEFAULT_RESULTS),
                        help="評估結果檔（預設 eval/results/llm_baseline.json）")
    parser.add_argument("--candidates", default=str(DEFAULT_CANDIDATES),
                        help="候選規則寫入位置（預設 eval/candidates.md）")
    parser.add_argument("--snapshot", metavar="LABEL",
                        help="只做快照：把目前的 Skill 存成 docs/evidence/power_guidance_<LABEL>.md")
    args = parser.parse_args()
    if args.snapshot:
        try:
            target = snapshot_skill(args.snapshot)
        except ImproveError as e:
            print(e)
            raise SystemExit(2) from e
        print(f"已快照 Skill：{target}")
        return
    raise SystemExit(run(Path(args.results), Path(args.candidates)))


if __name__ == "__main__":
    main()
