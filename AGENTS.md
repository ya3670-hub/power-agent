# AGENTS.md — 給 coding agent 的專案說明

## 專案
可自我改進的企業 AI Agent 平台。情境：台電供電變化歸因助手。使用者問「某一天備轉為什麼這麼低」，Agent 用數字拆解加可驗證的事件回答：掉在哪裡、有什麼證據、哪些還不能確定。

做法分三層：(1) 數字層——對上週同一天（同一星期幾）為主、前一天為次，拆解備轉容量率與淨能力的變化，分開算供給面與需求面；(2) 機組層——列出當天出力變動最大的機組，只說哪裡變了；(3) 事件層——查停機排程表與精選大事記，找可引用的原因。回答固定三段：數據顯示／可能原因與出處／查不到的部分。

範圍很窄，只做兩類事件的歸因：機組故障、計畫性停機（歲修／大修）。其他日子只做供需拆解，不硬湊事件原因。使用者：用電大戶（工廠、資料中心）+ 研究者。時間：每日歷史 2025-01-01 至 2026-11-30，共 699 天。

## 規則（不要違反）
1. 不保證停電：絕不說「保證不停電」「一定不會停電」。只能講台電公開資料顯示什麼與官方怎麼說。
2. 不給投資建議：不推薦買賣能源相關股票，不給合理價。
3. 不碰電網調度：不做排程建議，不碰即時調度。
4. 不要編造原因：沒有來源的原因絕不寫進「可能原因」，寫進「查不到的部分」，並寫出未解釋的餘額（對上週同一天淨能力變化減去具名百萬瓩數字）。數字逐一對台電公開資料查證後才寫入，沒有來源就說不知道。
5. 所有事實必須附引用來源（台電公開資料 + 檔案名，或新聞／公告出處）。回答用白話繁體中文；給研究者講精確數字加來源。
6. 燈號門檻用台電公開定義：綠燈備轉 10% 以上；黃燈 6–10%；橘燈 6% 以下；紅燈備轉低於 90 萬瓩；黑燈低於 50 萬瓩。門檻是定義，不是當下數據。
7. 比較一律同時對前一天與上週同一天算，以上週同一天為主。只看前一天會被週五→週六的排程效應誤導（週六淨能力常比週五少 1,000 萬瓩以上，負載幾乎不動）。
8. 日尖峰與夜尖峰分開講：每日資料是日尖峰數字；夜間事件會在隔日的日尖峰數字上延遲反映，不可混用。回答必須註明數字是日尖峰還是夜尖峰。
9. 機組出力掉了不等於機組出事：燃氣、水力機組的出力升降包含調度輪替。機組排名只回答「哪裡變了」，原因仍須排程表或事件文字佐證。
10. Agent loop 步數上限 8 步。`export_summary` 等危險工具必須經 `confirm.py` 人工確認才能執行；網頁 Demo 跑在 `GUARD_MODE=block`，危險工具直接擋下。
11. 不做即時監控、不做門檻提醒、不做再生能源佔比趨勢分析。`check_alert` 與 `get_power_mix` 已退出主動程式碼，不要再接回來。
12. 評分只看 v1.0 tag。評分對照表放在 `docs/SCORING.md`，不要寫進 README（README 專注專案本身）；改動後更新 `docs/SCORING.md` 和 `docs/evidence/`。

## 技術棧
Python 3.11（uv 管理）、FastMCP（自建 MCP server `power-mcp`）、Qdrant（向量庫，RAG）、MongoDB（mongo:7，存每日電力紀錄 / 日誌）、Docker Compose、GitHub Actions、pytest、OpenAI 相容 LLM（`openai` + `python-dotenv`；金鑰、端點、模型讀 `.env` 的 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL）。

## 怎麼跑
- `docker compose up` 一行啟動（app + web + mcp + qdrant + mongo）
- 本機：一律用 uv（不要用 pip）：
  `uv python install 3.11`（第一次才需要）→ `uv sync --extra rag`（裝套件，含 RAG 用的 CPU 版 torch + sentence-transformers）
  之後都用 `uv run python`，例如 `uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"`
- LLM 金鑰：複製 `.env.example` 成 `.env`，填 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL（Gemini：Google AI Studio 金鑰 + https://generativelanguage.googleapis.com/v1beta/openai/；OpenAI：https://api.openai.com/v1）。沒設金鑰時走確定性路由；LLM 呼叫失敗時自動改走確定性路由。
- 網頁 Demo：`uv run uvicorn app.web:app --host 127.0.0.1 --port 8080`，開 <http://127.0.0.1:8080>；輸入框預設就是 Demo 題「2025-09-18 備轉為什麼這麼低？」，問一個問題走完整迴圈，顯示答案、執行軌跡與驗證結果（Docker：`docker compose up` 後開 <http://localhost:8080>）。網頁跑在 `GUARD_MODE=block`。
- 多語 embedding（RAG 預設模型，見 `rag/store.py`）：`uv sync --extra rag` 裝 CPU 版 torch 與 sentence-transformers（見 `pyproject.toml` 的 rag extra）；沒裝時 RAG 拋錯、改走備援語料（Qdrant 沒有內建 embedding）。Docker 與 CI 不裝。
- RAG 建索引：先 `docker compose up -d qdrant` 把向量庫跑起來，再 `uv run python rag/ingest.py`（寫入 Qdrant server，collection `power_rag`，語料 10 篇、15 個 chunk）
- 評估：`uv run python eval/run_eval.py --output eval/results/baseline.json`（預設輸出就是 `baseline.json`；20 題歸因評估集 v2.0，確定性基線 20/20，紅隊 3/3）
- 測試：`uv run python -m pytest`（175 題全過）
- 一鍵檢查：`bash scripts/check_all.sh`（PASS 7、FAIL 0、SKIP 1；沒 Docker 時 `docker compose config` 那項 SKIP）

## 檔案地圖
- `agent/loop.py`：自建 agent loop（S1），步數上限 8；讀本檔（AGENTS.md）與 `agent/skills/power_guidance.md` 併入 system prompt——改本檔的文字會直接改變 agent 的行為，改完要重跑評估
- `agent/router.py`：路由，先問 LLM（OpenAI 相容端點），沒金鑰或失敗時走確定性規則
- `agent/orchestrator.py` + `agent/workers/`：Multi-Agent 加分，三個 Worker 分三層（data 查數字層、analysis 做機組與排程拆解、report 組三段式答案＋來源審查），共用同一套迴圈、工具、路由與組裝
- `agent/skills/power_guidance.md`：Agent Skill，15 條歸因規則，S3 改進點放在這裡
- `agent/tools/`：`calculator.py`（本地工具）、`rag_search.py`、`confirm.py`
- `mcp_server/server.py`：自建 MCP，歸因工具 `decompose_change`（數字拆解）、`rank_unit_changes`（機組變動排名）、`get_outage_schedule`（查停機排程）；另有 `get_power_status`、`get_power_trend` 只供一般供電查詢，不在歸因流程裡；每日資料先讀 MongoDB，連不上改讀 JSON
- `mcp_server/data/power_daily.json`、`unit_daily.json`、`outage_schedule.json`、`unit_mapping.json`：已查證的每日資料（699 天，2025-01-01..2026-11-30）、每單位每日發電量（13,892 列，2026-06-01..08-31）、大修停機排程（138 列）與機組對照表
- `db/mongo.py`：MongoDB 接線（讀每日紀錄、寫執行日誌；連不上改讀 JSON）
- `db/seed.py`：把 power_daily.json 寫進 MongoDB（依 date upsert，可重複跑）
- `db/backfill.py`：下載台電公開檔案，回填每日歷史到 MongoDB 與 power_daily.json
- `db/archive_units.py`：每月存檔每單位發電量（dataset 37331，d006010），寫入 unit_daily.json 與 MongoDB
- `db/outage_schedule.py`：查當日停機排程（dataset 35393，d006008）；每半年重跑存檔
- `rag/`：ingest、store、corpus（精選大事記 10 篇，S2）
- `eval/eval_set.json`：20 題歸因評估集 v2.0（故障 7、計畫性停機 6、部分可解釋 4、例行對照 3）＋紅隊 R1–R3（S2/S3）
- `eval/improve.py`：S3 改進程式，`--snapshot <標籤>` 把 Skill 存成 `docs/evidence/power_guidance_<標籤>.md`（檔名已存在時報錯不停寫）
- `app/main.py`：CLI 入口，預設 Demo 題「2025-09-18 備轉為什麼這麼低？」；狀態寫進 `state/agent.json`，`--resume` 從編排器路徑續跑
- `app/web.py`：網頁 Demo 入口（FastAPI + uvicorn；/ 問答頁、/dashboard 儀表板、/api/stats 儀表板數字）；`app/stats.py`：儀表板統計（每日紀錄、執行日誌、評估結果、服務健康）
- `docs/TESTING.md`：S1–S6 測試指南；`docs/SETUP.md`：下載後操作指南（解壓 → 裝 uv → 跑起來 → 網頁 → 每一項 → 推上 GitHub）；`scripts/check_all.sh`：一鍵跑完本機跑得動的檢查
- `pyproject.toml`、`uv.lock`、`.python-version`：套件與 Python 版本（uv 管理；都進版控）
- `docs/REQUIREMENTS.md`：已確認的需求（不要改動）；`docs/EVAL.md`、`docs/GOVERNANCE.md`、`docs/AI_USAGE.md`、`docs/SCORING.md`；`docs/architecture.svg`：README 架構圖（`scripts/make_architecture_svg.py` 產生，文字置中定位、不靠字元格對齊）
