# 下載後操作指南

下載 zip 後照這份文件一步步做。全部指令都在專案根目錄（`power-agent/`）下跑。

## 1. 解壓，進目錄

```bash
unzip power-agent-20261228-v11.zip
cd power-agent
```

## 2. 裝 uv（第一次才需要）

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

裝完重開終端機，再確認：

```bash
uv --version
```

## 3. 裝 Python 3.11（第一次才需要）

```bash
uv python install 3.11
```

注意：macOS 內建的 `python3` 可能是 3.9，跑這個專案會報錯（`TypeError: unsupported operand type(s) for |`），一定要用 uv 裝 3.11。

## 4. 裝套件

```bash
uv sync --extra rag
```

`--extra rag` 會裝 RAG 用的 CPU 版 torch 和 sentence-transformers。沒加這個也能跑，但向量檢索會改走備援語料（數字不受影響，仍由 MCP 工具提供）。

## 5. 跑起來：兩種方式選一種

### 方式 A：Docker 一鍵（先跑這個，最簡單）

```bash
docker compose up --build
```

預期：app 印出 Demo 題的答案與 trace 後結束；其餘四個服務（web、mcp、qdrant、mongo）都 healthy。網頁開 <http://localhost:8080>。

### 方式 B：本機跑（不用等整個 Docker）

先把向量庫和資料庫跑起來：

```bash
docker compose up -d qdrant mongo
```

再建向量索引（第一次才需要，15 個 chunk）：

```bash
uv run python rag/ingest.py
```

## 6. 網頁怎麼開

本機：

```bash
uv run uvicorn app.web:app --host 127.0.0.1 --port 8080
```

- 問答頁：<http://127.0.0.1:8080>（輸入框預設就是 Demo 題，按「問 Agent」）
- 儀表板：http://127.0.0.1:8080/dashboard

Docker：`docker compose up` 後開 <http://localhost:8080>，儀表板是 <http://localhost:8080/dashboard>。

網頁 Demo 預設跑在 `GUARD_MODE=block`（見 `app/web.py` 與 `compose.yaml` 的 web 服務）：要求執行危險工具（例如匯出摘要）時直接回 422，不進迴圈、不等人工確認。網頁無人值守，等確認會卡住 server 的 worker；CLI 仍維持互動確認。

## 7. 每個項目怎麼做

| 項目 | 指令 | 預期結果 |
|---|---|---|
| S1 Agent 與工具 | `uv run python -m app.main "2025-09-18 備轉為什麼這麼低？"` | 5 步、done、verify PASS，答案含 2025-09-18 日尖峰 6.11% 黃燈、具名原因 290 萬瓩、三段式結構 |
| S2 RAG 與評估 | `uv run python eval/run_eval.py` | 20/20（Qdrant 路徑確定性基線，紅隊 3/3，見 `docs/EVAL.md`） |
| S3 自我改進 | 先填好 `.env`（LLM 金鑰、端點、模型名稱），再跑 `uv run python eval/run_eval.py --output eval/results/llm_baseline.json`，改 Skill 前先 `uv run python eval/improve.py --snapshot v1` 快照（存成 `docs/evidence/power_guidance_v1.md`；舊的 v1 已刪除，跑了會重新產生），跑 `uv run python eval/improve.py eval/results/llm_baseline.json` 產生 `eval/candidates.md`，人審核後把通過的規則搬進 `agent/skills/power_guidance.md`，`--snapshot v2` 後同一份評估集再跑 `uv run python eval/run_eval.py --output eval/results/improved.json`，前後對照表填進 `docs/EVAL.md` | 接線已完成，填好金鑰就能跑；確定性基線已是 20/20，S3 要等接上 LLM 後跑 |
| S4 容器化與 CI | `docker compose up --build`；`bash scripts/check_all.sh` | app 印出答案、各服務 healthy；check_all 印 PASS 7、FAIL 0（docker compose config 在沒 Docker 的機器上顯示 SKIP） |
| S5 文件 | 打開 `README.md`、`docs/GOVERNANCE.md`、`docs/AI_USAGE.md`、`docs/SCORING.md` | 文件齊全 |
| S6 發表 | 開網頁問 Demo 題（第 6 節），截圖存 `docs/evidence/demo-screenshot.png`；儀表板截圖存 `docs/evidence/dashboard-screenshot.png` | 頁面顯示答案、5 步、驗證 PASS、執行軌跡 |

一鍵檢查（一次跑完本機跑得動的部分）：

```bash
bash scripts/check_all.sh
```

更詳細的測試步驟見 `docs/TESTING.md`。

## 8. 推上 GitHub（第一次）

先在 GitHub 網站開一個新 repo（名字建議 `power-agent`），不要勾選加 README（專案裡已經有了）。

```bash
git init
git add .
git commit -m "v1.0: 台電供電變化歸因助手"
git branch -M main
git remote add origin https://github.com/ya3670-hub/power-agent.git
git push -u origin main
```

打 v1.0 tag（評分只看這個 tag）：

```bash
git tag v1.0
git push origin v1.0
```

再到 GitHub 看 Actions 綠燈，截圖存 `docs/evidence/ci-green.png`。

## 9. 常見問題

- `TypeError: unsupported operand type(s) for |`：Python 太舊（3.9），照第 3 節用 uv 裝 3.11。
- RAG 顯示「備援，未走向量庫」：Qdrant 是空的，先跑 `uv run python rag/ingest.py`；Docker 裡是正常的（image 不裝 torch），數字不受影響。
- MongoDB log 出現 `Connection ended`：正常的健康檢查連線紀錄，不是錯誤。
- `docker compose up` 說 qdrant image 找不到：舊版的 tag 問題，v11 已經修成 `v1.21.0`，直接用 v11 的檔案。
