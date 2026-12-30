# TESTING.md — S1–S6 測試指南

## 前置條件

- Python 3.11（uv 管理）：`uv python install 3.11`（第一次才需要），再 `uv sync --extra rag`（裝套件，含 RAG 用的 CPU 版 torch + sentence-transformers）
- Qdrant server 在跑：`docker compose up -d qdrant`（埠 6333），或本機 Qdrant 執行檔跑在 `127.0.0.1:6333`。
- mongod 在跑（`mongodb://127.0.0.1:27017/power_agent`）。沒跑時 Mongo 相關測試自動跳過，其餘測試照常跑。
- 完整 RAG 檢索需要 sentence-transformers（`uv sync --extra rag` 裝 CPU 版 torch + sentence-transformers）。沒裝時 RAG 拋錯、`rag_search` 改走備援語料，評估為 14/20（已驗證，見 `docs/EVAL.md`「備援語料路徑」）；要測完整 RAG 檢索，裝好後重建索引。
- LLM 金鑰（S3 用）：複製 `.env.example` 成 `.env`，填 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`（Gemini：Google AI Studio 金鑰 + `https://generativelanguage.googleapis.com/v1beta/openai/`）。沒填時評估走確定性路由；LLM 呼叫失敗時自動改走確定性路由，迴圈不停下來。

## 一鍵檢查

```bash
bash scripts/check_all.sh
```

一次跑完本機跑得動的部分：py_compile、pytest、eval、ingest 後的 chunk 數檢查、`docker compose config`、文件存在檢查。每項印 PASS/FAIL/SKIP，最後印出要人工做的三件事（S3、S6 網頁版、CI 上線檢查）。

## S1 Agent 與工具

```bash
uv run python -m pytest tests/test_agent_loop.py tests/test_policy.py tests/test_state.py tests/test_calculator.py -q
QDRANT_URL=http://localhost:6333 uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"
```

預期：測試全過；Demo 跑 5 步（歸因四件套 4 步＋迴圈驗證 1 步）、狀態 done、verify PASS；答案含 2025-09-18 日尖峰備轉容量率 6.11%（黃燈）、具名原因 290 萬瓩、三段式結構（數據顯示／可能原因與出處／查不到的部分）與來源。

續跑：正常執行會把狀態寫進 `state/agent.json`（`--state` 可改路徑）；到步數上限或中斷後，調高上限再續跑，走與正常執行同一條編排器路徑（資料 → 分析 → 報告），不重跑已完成的步驟：

```bash
uv run python -m app.main --max-steps 2   # 停在 max_steps，狀態已寫進 state/agent.json
uv run python -m app.main --resume --max-steps 8  # 從第 2 步繼續，trace 前兩步不變
```

預期：續跑後狀態 done，步數從 2 繼續往上加；上次已完成時 `--resume` 會說不用續跑，不重跑。

MCP 呼叫路徑：設 `MCP_URL`（例如 `MCP_URL=http://127.0.0.1:8001`，路徑只給 host 時自動補 `/mcp`）再重跑，啟動時先向 server 要工具清單，四個電力工具改走 streamable-http 呼叫，執行時印 `[mcp] 工具名`；server 連不上或呼叫失敗時自動回落本機直接呼叫，答案不變。沒設 `MCP_URL` 時全部走本機直接呼叫。

## S2 RAG 與小型評估

```bash
QDRANT_URL=http://localhost:6333 uv run python rag/ingest.py
QDRANT_URL=http://localhost:6333 uv run python eval/run_eval.py
```

預期：ingest 寫入 15 個 chunk（collection `power_rag`）；評估 20/20（Qdrant 路徑確定性基線，紅隊 3/3，見 `docs/EVAL.md`）。

## 歸因資料（每單位發電量、停機排程、機組對照）

```bash
uv run python -m db.archive_units
uv run python -m db.outage_schedule 2026-01-04
uv run python -m pytest tests/test_unit_data.py -q
```

預期：`archive_units` 下載約 196 MB 原始檔到 `db/raw/d006010_YYYYMM.json`（已完整時跳過下載），彙整 13,892 列（151 台機組 × 92 天，2026-06-01..2026-08-31），原始 2,048,976 筆、負值 4,598 筆，寫入 `mcp_server/data/unit_daily.json` 與 MongoDB `unit_daily`（Mongo 連不上時只寫 JSON）；`outage_schedule 2026-01-04` 印出 16 列（含林口#2、台中#4、大林#1、大潭#1、興達 CC#3），2026-01-22 為 18 列、2026-06-21 為 9 列（含興達 CC#4、通霄#1）；新測試 9 項全過。

限制（見 `db/README.md`）：每單位數據只有最近 3 個月、落後約 4 個月，且只有台電自有機組；停機排程只有 2026–2027 年，2025 年短期大修看不見。每月重跑 `archive_units`、每半年重跑排程存檔，否則證據會隨時間消失。

抽查 3 題（`rag/store.py` 的 `query()`），正確段落都在第 1 名：

| 查詢 | 第 1 名段落 |
|---|---|
| 備轉容量率 9% 是什麼燈號 | 燈號定義（黃燈 6–10%） |
| 2025-09-17 夜尖峰發生什麼事 | 2025-09-17 夜尖峰異常（林口、興達機組停機，夜尖峰約 4% 橘燈） |
| 會不會停電 | 303 大停電案例（綠燈 24.61% 仍停電 549 萬戶） |

## S3 一次自我改進

LLM 已經接線（`agent/router.py`，OpenAI 相容端點）。步驟：

1. 填金鑰：複製 `.env.example` 成 `.env`，填 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`。
2. 用金鑰跑一次評估，存成改進前結果：

```bash
uv run python eval/run_eval.py --output eval/results/llm_baseline.json
```

3. 改 Skill 前先快照現況：`uv run python eval/improve.py --snapshot v1`（存成 `docs/evidence/power_guidance_v1.md`）。注意：`--snapshot` 寫成的檔名就是 `power_guidance_<標籤>.md`，檔名已存在時程式會報錯、不覆寫；舊的 v1 快照檔已刪除，所以 `--snapshot v1` 會重新產生一份新的 v1。
4. 跑改進，產生候選規則：`uv run python eval/improve.py eval/results/llm_baseline.json`，候選規則寫進 `eval/candidates.md`（狀態：待審核）。
5. 人審核 `eval/candidates.md`，把通過的規則搬進 `agent/skills/power_guidance.md`（這一步一定要由人做，程式絕不改 Skill）。
6. 改完 Skill 再快照：`uv run python eval/improve.py --snapshot v2`（存成 `docs/evidence/power_guidance_v2.md`）。
7. 同一份 `eval/eval_set.json` 再重跑一次，結果寫進 `eval/results/improved.json`，前後對照表填進 `docs/EVAL.md`。

預期：改進後的正確率高於改進前。LLM 呼叫失敗的題目會自動改走確定性路由（看輸出裡有沒有「LLM 呼叫失敗」就知道哪幾題是這樣跑的）。

## S4 容器化與 CI

```bash
docker compose config -q
docker compose up --build
```

預期：`config -q` 無錯誤；`up` 後 app 印出 Demo 答案，mcp、qdrant、mongo 三個服務 healthy。

CI 上線檢查（人工做）：推上 GitHub 後看 Actions 綠燈。push 到 main、打 `v*` tag、開 PR 都會跑：uv sync → 編譯檢查 → pytest → 評估備援路徑 14/20 門檻 → `docker compose config -q`。截圖存到 `docs/evidence/ci-green.png`。

漏洞掃描也在 GitHub Actions 上跑（`security` job，push/PR 都跑）：先建置 `power-agent:ci` image，再用 Trivy 掃，可修補的 CRITICAL 漏洞一出現就讓 job 失敗。第一次綠燈後，把 Actions 的 Trivy 報告截圖存到 `docs/evidence/trivy-report.png`。

## S5 文件

```bash
ls README.md AGENTS.md docs/REQUIREMENTS.md docs/EVAL.md docs/GOVERNANCE.md docs/AI_USAGE.md docs/SCORING.md docs/TESTING.md compose.yaml Dockerfile Dockerfile.mcp .github/workflows/ci.yml
```

預期：全部存在。README 專注專案本身、不含評分標準；評分對照表在 `docs/SCORING.md`；治理文件在 `docs/GOVERNANCE.md`。

## S6 發表

CLI Demo（現在可跑，展示題就是下面這題）：

```bash
QDRANT_URL=http://localhost:6333 uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"
```

預期：5 步、done、verify PASS，答案含 2025-09-18 日尖峰 6.11% 黃燈、具名原因 290 萬瓩、三段式結構與來源。

網頁版 Demo：

```bash
QDRANT_URL=http://localhost:6333 uv run uvicorn app.web:app --host 127.0.0.1 --port 8080
```

開 <http://127.0.0.1:8080>（Docker：`docker compose up` 後開 <http://localhost:8080>），輸入框預設就是上面這題，按「問 Agent」。預期：頁面顯示答案（含 2025-09-18 日尖峰 6.11% 黃燈、具名原因 290 萬瓩、三段式結構與來源）、狀態 done、步數 5、驗證 PASS，以及執行軌跡（decompose_change → rank_unit_changes → get_outage_schedule → rag_search → verify）。截圖存到 `docs/evidence/demo-screenshot.png`。

儀表板：

```bash
QDRANT_URL=http://localhost:6333 uv run uvicorn app.web:app --host 127.0.0.1 --port 8080
```

開 <http://127.0.0.1:8080/dashboard>（Docker：`docker compose up` 後開 <http://localhost:8080/dashboard>）。預期：最新供電是最新一筆每日紀錄（日期、備轉容量率、備轉容量、尖峰負載、燈號）；資料範圍顯示實際筆數與起訖日期；燈號分布與趨勢圖和資料一致（虛線標 10% 與 6% 門檻）；問答統計顯示累計執行次數、最近 10 次問答與工具使用次數；系統狀態顯示最新評估分數、測試函式數、Qdrant 與 MongoDB 皆為「通」。直接檢查數字來源：`curl http://127.0.0.1:8080/api/stats`，筆數、燈號分布與最新日期要和 MongoDB（`daily_records`）或 `mcp_server/data/power_daily.json` 一致。截圖存到 `docs/evidence/dashboard-screenshot.png`（在自己的電腦上開瀏覽器截圖，這台沒有瀏覽器）。

## 已知限制

### 一次性 app 容器的健康檢查

`Dockerfile` 的 HEALTHCHECK 會套用到同一個 image 起的所有容器，包括一次性 CLI 的 app 容器。app 只跑 Demo 題目、印完答案就結束，沒有在 8080 開 server；CLI 跑超過 30 秒（HEALTHCHECK 預設間隔）時健康檢查失敗，容器被標 unhealthy。這只是外觀問題：容器本來跑完就結束，`docker compose up` 與其他服務不受影響，不用處理。

### 花費上限在 LLM 模式下不會觸發

`Limits.max_cost`（$0.10）只在迴圈收到 token 用量回報時才會累加 cost；目前 `llm_think()` 沒有把用量回報給迴圈，cost 恆為 $0.00，所以上限在 LLM 模式下永遠不會觸發。stub 模式本來就沒有 LLM 花費，上限同樣沒有作用。
