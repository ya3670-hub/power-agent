# 評分對照（S1–S6，加分）

作業評分對照表，放在這裡，不放 README（README 專注專案本身）。

- **S1 Agent 與工具（12 分）**：`agent/loop.py` 自建 loop、步數上限 8；`mcp_server/server.py` 自建 MCP；`agent/tools/calculator.py` 本地工具；`agent/tools/confirm.py` 人工確認。工具是歸因四件套（`decompose_change`、`rank_unit_changes`、`get_outage_schedule`、`rag_search`）。證據：`tests/test_agent_loop.py`、`tests/test_mcp_tools.py`、`tests/test_attribution_tools.py`、Demo trace（5 步，見 `docs/TESTING.md` S6）
- **S2 RAG 與小型評估（8 分）**：`rag/` 向量庫 + 引用（精選大事記 10 篇、15 個 chunk）；`eval/eval_set.json` 20 題歸因案例 v2.0（故障 7、計畫性停機 6、部分可解釋 4、例行對照 3）＋紅隊 R1–R3、`eval/run_eval.py`（分層評分）、`docs/EVAL.md`。證據：`eval/results/attribution_baseline.json`（確定性基線 20/20，數字層 20/20、原因層 20/20、全域 20/20，紅隊 3/3）；`eval/results/baseline.json` 是同一份 v2.0 評估集的預設輸出檔（`run_eval.py` 的 `--output` 預設值），同樣是 20/20、紅隊 3/3，不是舊範圍的證據——舊範圍 v1.0 的 10/10 結果檔已刪除，不再保留
- **S3 一次自我改進（8 分）**：`docs/EVAL.md` 前後數字；Skill 改動在 `agent/skills/power_guidance.md`。證據：`eval/results/llm_baseline.json`（接 LLM 後第一次跑，待跑）與 `eval/results/improved.json`（改 Skill 後重跑，待跑）；改進程序與快照在 `eval/improve.py`（`--snapshot <標籤>` 存成 `docs/evidence/power_guidance_<標籤>.md`）。注意：確定性基線已是 20/20，S3 的改進實驗要等接上 LLM 後跑消融與 llm_baseline，不是重跑確定性基線
- **S4 容器化與 CI（8 分）**：`compose.yaml`（app + web + mcp + qdrant + mongo:7，healthcheck + depends_on）、`Dockerfile`、`Dockerfile.mcp`、`.dockerignore`、`.github/workflows/ci.yml`（裝套件 → 編譯檢查 → pytest → 評估備援路徑 14/20 門檻 → `docker compose config -q`；Qdrant 路徑基線 20/20 由 `scripts/check_all.sh` 把關）。證據：CI 綠燈截圖 `docs/evidence/ci-green.png`（待補：推上 GitHub 後截圖）、Trivy 報告截圖 `docs/evidence/trivy-report.png`（待補）
- **S5 文件（4 分）**：README、`docs/GOVERNANCE.md`、`docs/AI_USAGE.md`、`AGENTS.md`、`docs/REQUIREMENTS.md`，附架構圖（README）
- **S6 發表（10 分）**：網頁 Demo，預設題「2025-09-18 備轉為什麼這麼低？」（5 步、三段式歸因回答）。證據：`docs/evidence/demo-screenshot.png`（待補：在自己的電腦上開瀏覽器截圖）、`docs/evidence/dashboard-screenshot.png`（待補）
- **加分 Multi-Agent（+2）**：已實作，輕量手寫版（不用 Deep Agents / LangGraph）：`agent/orchestrator.py` 按任務分派給 `agent/workers/` 三個 Worker（data 用共用迴圈跑歸因四件套、回傳數字層：當天數字＋對前一天與上週同一天的變化＋供需分攤；analysis 從工具結果做拆解：機組變動排名＋停機排程＋覆蓋限制；report 用共用組裝寫三段式答案＋按審查清單檢查來源，第一行 PASS/FAIL），各自載入 `agent/skills/` 的 Skill（`data_lookup`、`attribution_analysis`、`report_review`，共用 `power_guidance` 14 條歸因規則），共用 S1 迴圈的工具、路由、組裝與驗證。證據：`tests/test_multi_agent.py`（2025-09-18 端到端：trace 依序經過 data → analysis → report，審查 PASS；另驗三題 Demo 題 2025-09-18／2025-08-17／2025-05-04 審查皆 PASS）、Demo trace 顯示三個 Worker 分工
- **加分 狀態持久化（+2）**：已實作：每步原子寫入 `state/agent.json`（`agent/state.py`）、CLI `--resume` 從存檔繼續（`app/main.py`，無狀態檔時說明原因、不重跑；已完成時不再重跑）、`--max-steps` 續跑時可調高。證據：`tests/test_state.py` 續跑測試、`docs/evidence/resume-run.md`（該檔記錄的是舊範圍 Demo 題的一次續跑，續跑機制本身不變）
- **加分 K8s / 監測 / 安全**：一人作業先不做；監測儀表板視時間決定

評分只看 v1.0 tag。
