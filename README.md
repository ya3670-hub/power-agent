# 台電供電變化歸因助手

用電大戶（工廠、資料中心）與研究者的供電變化歸因服務。你問某一天備轉為什麼這麼低，Agent 用數字拆解加可驗證的事件回答：掉在哪裡、有什麼證據、哪些還不能確定。

> 歸因與說明，不是台電官方工具。不保證是否停電，不給投資建議，不碰電網調度。燈號門檻用台電公開定義：綠燈備轉 10% 以上；黃燈 6–10%；橘燈 6% 以下；紅燈備轉低於 90 萬瓩；黑燈低於 50 萬瓩。

## 功能

- **歸因回答**：指定一天，拆解備轉偏低的原因，分三段回答：數據顯示／可能原因與出處／查不到的部分。
- **數字拆解**：備轉容量率與淨能力對前一天、對上週同一天的變化，分開算供給面與需求面各佔多少。
- **機組變動排名**：列出當天出力變動最大的機組，說出哪裡變了，不直接說為什麼變。
- **事件歸因**：只做兩類事件的歸因——機組故障、計畫性停機（歲修／大修），每一項原因附來源。
- **研究者引用**：歸因摘要附精確數字與來源；沒有來源的變化寫進「查不到的部分」，並寫出未解釋的餘額。

第一版範圍：全台灣；歸因項目為備轉容量率、備轉容量、尖峰負載、淨供電能力、機組出力變動、計畫性停機排程、故障事件；每日歷史 2025-01-01 至 2026-11-30，共 699 天（來源檔最新日期），之後每月繼續收每日資料，每單位發電量與停機排程同步存檔。不做即時監控與門檻提醒，不做再生能源佔比趨勢分析。

## 快速開始

第一次下載後，照 `docs/SETUP.md` 一步步做（解壓 → 裝 uv → 裝套件 → 跑起來 → 網頁 → 每一項 → 推上 GitHub）。

需求：Docker 與 Docker Compose。

```bash
docker compose up
```

服務一覽（`docker compose ps` 看狀態與健康）：

| 服務 | 內容 | 對外埠 |
|---|---|---|
| app | 跑預設 Demo 題目、印出答案與 trace 後結束（一次性 CLI） | 無 |
| web | 網頁 Demo：輸入框問一個問題，走完整流程，顯示答案、執行軌跡與驗證結果；另有儀表板（/dashboard） | 8080 |
| mcp | 自建 power-mcp，streamable-http | 8001 |
| qdrant | Qdrant 向量庫 server | 6333（REST；gRPC 6334 只開給本機） |
| mongo | MongoDB 7，存每日電力紀錄 | 27017 |

`docker compose up` 會等 mongo、mcp、qdrant 都 healthy 才啟動 app；web 等 qdrant、mongo healthy 才啟動。網頁開 http://localhost:8080。 資料放在 named volume（`qdrant-data`、`mongo-data`），`docker compose down` 不會刪資料，`down -v` 才會刪，慎用。金鑰從 `.env` 讀（複製 `.env.example` 成 `.env`）。驗證方式：`docker compose up --build`，看 app 印出 Demo 答案、其餘四個服務 healthy、網頁開得了。

本機跑法（不用 Docker，用 uv）。先裝 uv（macOS：`curl -LsSf https://astral.sh/uv/install.sh | sh`，裝完重開終端機），本機跑之前先 `docker compose up -d qdrant` 把向量庫跑起來，再跑 ingest／評估／測試：

```bash
uv python install 3.11   # 第一次才需要；裝好 Python 3.11
uv sync --extra rag       # 裝套件（含 RAG 用的 CPU 版 torch + sentence-transformers）
uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"
```

網頁 Demo（本機）：

```bash
uv run uvicorn app.web:app --host 127.0.0.1 --port 8080   # 開 http://127.0.0.1:8080，輸入框問一個問題走完整流程
```

## LLM 金鑰

路由預設走確定性規則，不用金鑰也能跑。要讓 LLM 決定下一步（S3 評估要用），填金鑰：

1. 複製 `.env.example` 成 `.env`，填 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`。
2. Gemini：去 Google AI Studio 申請金鑰，`LLM_BASE_URL` 填 `https://generativelanguage.googleapis.com/v1beta/openai/`，`LLM_MODEL` 填輕量模型名稱（查 Google AI Studio 目前文件）。OpenAI：`LLM_BASE_URL` 改成 `https://api.openai.com/v1`。
3. 在 Console 設定花費上限。`.env` 不進版控（已在 `.gitignore`）；金鑰一旦 push 上 GitHub，立即撤銷重產，只刪 commit 不夠。
4. 測試：`uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"`。有金鑰時路由由 LLM 決定，LLM 呼叫失敗時自動改走確定性路由，迴圈不停下來；沒設金鑰時照舊走確定性路由。

## 用法

### 網頁 Demo

開 http://127.0.0.1:8080 （本機）或 http://localhost:8080 （Docker），在輸入框問一個問題，按「問 Agent」。頁面顯示答案、狀態與步數、驗證結果（PASS/FAIL），以及執行軌跡（每一步用了哪個工具、判定、結果開頭）。預設題目就是 Demo 題：「2025-09-18 備轉為什麼這麼低？」

### 儀表板

開 http://127.0.0.1:8080/dashboard （Docker 用 http://localhost:8080/dashboard ），或從問答頁點「儀表板」。顯示最新供電數字（日期、備轉容量率、備轉容量、尖峰負載、燈號）、資料範圍與燈號分布、備轉容量率趨勢圖（整段歷史，標 10% 與 6% 燈號門檻線）、問答統計（累計執行次數、最近 10 次問答、工具使用次數），以及系統狀態（最新評估分數、測試函式數、Qdrant 與 MongoDB 是否連得上）。數字由 `/api/stats` 即時讀出：每日紀錄先讀 MongoDB，連不上改讀 JSON 檔案；執行日誌只存在 MongoDB，連不上就顯示看不到，不編數字。頁面不連外部服務，離線也能開。

### 命令列

問一個問題，Agent 會走完整流程：數字拆解 → 機組變動排名 → 停機排程 → 精選大事記 → 生成三段式答案與引用來源。

```bash
uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"
```

Agent 會：呼叫 MCP `decompose_change`、`rank_unit_changes`、`get_outage_schedule`、本地 `rag_search` → 生成三段式歸因回答（數據顯示／可能原因與出處／查不到的部分）+ 引用來源。

## 架構

```
┌──────────────────────────────────────────────────────────────┐
│使用者提問：某天備轉為什麼這麼低                                    │
└──────────────────────────────┬───────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────┐
│Orchestrator（agent/orchestrator.py）                          │
│data → analysis → report                                      │
└──────────────────────────────┬───────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────┐
│共用迴圈 Harness（agent/loop.py）                               │
│路由：LLM，沒金鑰走確定性規則；步數上限 8                            │
└──────────────────────────────┬───────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────┐
│歸因工具（自建 MCP power-mcp＋本地 rag_search）                   │
│decompose_change、rank_unit_changes、                         │
│get_outage_schedule、rag_search                               │
└─────────┬─────────────────────┬─────────────────────┬────────┘
          ▼                     ▼                     ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
│數字層             │  │機組層             │  │事件層              │
│當天數字＋          │  │出力變動最大的       │  │排程表命中＋        │
│兩個基準日          │  │機組排名            │  │精選大事記出處      │
│─────────────     │  │─────────────     │  │─────────────     │
│每日供需           │  │每單位發電量         │  │停機排程 35393     │
│699 天            │  │37331 存檔         │  │＋Qdrant RAG      │
│JSON / MongoDB    │  │                  │  │精選大事記 10 篇    │
└──────────────────┘  └──────────────────┘  └──────────────────┘

人工確認：危險工具（匯出摘要）須人工確認；執行軌跡與日誌寫進 MongoDB。
```

- **Agent**：自建迴圈（`agent/loop.py`），步數上限 8 步；路由先問 LLM（`agent/router.py`，OpenAI 相容端點），沒金鑰或 LLM 失敗時改走確定性路由；危險工具須人工確認。Multi-Agent 加分：`agent/orchestrator.py` 按任務分派給三個 Worker（data 查數字層、analysis 做機組與排程拆解、report 組三段式答案＋來源審查），共用同一套迴圈、工具、路由與組裝。
- **工具**：歸因四件套——自建 MCP server（`mcp_server/server.py`）提供 `decompose_change`（數字拆解）、`rank_unit_changes`（機組變動排名）、`get_outage_schedule`（停機排程），加上本地 `rag_search`（精選大事記）；`get_power_status`、`get_power_trend` 只供一般供電查詢，不在歸因流程裡。
- **RAG**：Qdrant 向量庫（`rag/`），語料為精選大事記 10 篇（故障／大修事件、燈號定義），15 個 chunk，混合檢索（向量相似度 + 中文關鍵字），top_k=3，答案附引用來源。備援語料路徑（沒 Qdrant 時）評估 14/20，差別全在原因層的檢索品質。
- **自我改進**：記錄失敗案例 → 改 prompt / 規則 / Skill → 用同一份 20 題歸因評估集重跑，看前後數字（見 `docs/EVAL.md`）。
- **資料儲存**：MongoDB（`mongo:7`）存每日電力紀錄（`power_agent.daily_records`）與執行日誌（`power_agent.agent_logs`，每次執行寫一筆）。MCP 工具先讀 MongoDB，讀不到改讀 JSON 檔案。Qdrant 存 RAG 向量。儀表板讀 MongoDB 日誌：業務儀表板看使用者問了什麼，監測儀表板看 Agent 跑得好不好。

## 資料來源

- 台電各機組發電量、今日用電量與供電能力、昨日尖峰備轉、過去每日電力供需（data.gov.tw、dashboard.tw 彙整，政府資料開放授權，需標示來源）。
- 台電官網今日用電量頁面：燈號定義與當日備轉。

每日紀錄：2025-01-01 至 2026-11-30，共 699 天，0 缺日（來源檔最新日期 2026-11-30）。日尖峰燈號綠燈 664 天、黃燈 35 天；2025-09-17 夜尖峰約 4% 橘燈保留為異常註記（日尖峰數字是 10.61%，是不同時刻）。每單位發電量與停機排程見 `mcp_server/data/unit_daily.json`、`outage_schedule.json`。

所有數字逐一對公開資料查證後才寫入，沒有來源就說不知道，不編數字。

## 開發

套件用 uv 管理（`pyproject.toml` + `uv.lock`，都進版控）；加套件用 `uv add <套件>`，加完 `uv.lock` 也要一起提交。完整 RAG 要 `uv sync --extra rag`（裝 CPU 版 torch + sentence-transformers；Docker 與 CI 不裝）。

```bash
uv run python -m pytest            # 測試
uv run python rag/ingest.py        # 重建 RAG 索引（寫入 Qdrant server，collection power_rag）
uv run python eval/run_eval.py     # 跑 20 題歸因評估集
uv run python -m db.seed           # 把 power_daily.json 寫進 MongoDB（依 date upsert，可重複跑）
uv run python -m db.backfill       # 重新下載台電公開檔案，回填每日歷史到 MongoDB 與 power_daily.json
```

評估集與結果在 `eval/`（`eval_set.json`、20 題已查證、`eval/results/`），評估設計見 `docs/EVAL.md`。

## 目錄結構

```
agent/            自建 loop、路由、驗證、狀態、Multi-Agent workers、Skills
app/              入口（python -m app.main 是 CLI；app.web 是網頁 Demo，FastAPI + uvicorn）
mcp_server/       自建 power-mcp + 電力資料（JSON）
db/               MongoDB 接線（mongo.py）、seed、backfill、原始 CSV（raw/）
rag/              語料、ingest、向量庫接線
eval/             20 題歸因評估集、評分程式、結果
docs/             需求、評估設計、治理文件、AI 使用說明、評分對照
tests/            測試
compose.yaml      app + mcp + qdrant + mongo，一行啟動
pyproject.toml    套件清單（uv）；uv.lock 鎖定版本；.python-version 固定 Python 3.11，三個都進版控
```

## 目前進度

- 資料：每日紀錄 699 天（2025-01-01 至 2026-11-30），日尖峰燈號綠燈 664 天、黃燈 35 天；每單位發電量 13,892 列（2026-06-01..08-31）、停機排程 138 列。
- MongoDB 已接線：每日電力紀錄與執行日誌寫進 MongoDB（mongo:7），MCP 工具先讀 MongoDB，讀不到改讀 JSON 檔案。
- 向量庫：Qdrant server 跑在 6333（REST），app 透過 QDRANT_URL 連它；索引資料在 qdrant-data volume。
- 網頁 Demo：`uv run uvicorn app.web:app --host 127.0.0.1 --port 8080` 開 http://127.0.0.1:8080 （Docker 用 http://localhost:8080 ），輸入框問一個問題走完整流程，顯示答案、執行軌跡與驗證結果。儀表板在 /dashboard：最新供電數字、燈號分布、備轉趨勢圖、問答統計與系統狀態，數字從 MongoDB 與評估結果檔即時讀出。Docker image 不裝 RAG 用的 torch，向量檢索改走備援語料；數字仍由 MCP 工具提供，答案不變。
- 評估集 v2.0（20 題歸因案例），確定性基線 20/20（數字層 20/20、原因層 20/20、全域 20/20，紅隊 3/3）；測試 172/172。
- LLM 已接線：`agent/router.py` 用 OpenAI 相容端點接 LLM（Gemini：Google AI Studio 金鑰 + `https://generativelanguage.googleapis.com/v1beta/openai/`；金鑰、端點、模型寫在 `.env` 的 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`），沒設金鑰時走確定性路由，LLM 失敗時自動改走確定性路由。S3 程序見 `docs/EVAL.md`。

## 文件

- `docs/REQUIREMENTS.md`：已確認的需求
- `docs/EVAL.md`：評估設計、20 題對照表、RAG 設定
- `docs/TESTING.md`：S1–S6 測試指南
- `docs/GOVERNANCE.md`：治理：權限、風險、留存紀錄
- `docs/AI_USAGE.md`：AI 使用說明
- `AGENTS.md`：給 coding agent 的專案說明
