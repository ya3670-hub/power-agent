# 續跑（--resume）操作紀錄

日期：2026-12-29。環境：本機，mongod 在 27017、Qdrant 在 127.0.0.1:6333，沒有 LLM 金鑰，走確定性路由。

## 做法說明

沒有偽造 Ctrl+C 中斷 transcript。這次用步數上限把一次執行停在半途——範例程式本身就是這樣設計續跑觸發條件的（上次因為上限停下，調高上限後繼續）。先以 `max_steps=2` 跑到 `max_steps` 停下（狀態已寫入 `state/agent.json`），再用 `--resume` 繼續跑到完成。

## 1. 跑一半停下

```bash
uv run python -c "
from agent.loop import Harness, Limits
h = Harness(state_path='state/agent.json', limits=Limits(max_steps=2), log=lambda *a, **k: None)
s = h.new_state('今天備轉容量率多少？最近一週趨勢怎麼樣？今晚工廠該怎麼排程？')
h.run(s)
print('stopped:', s.status, '| steps:', s.steps)
"
```

輸出（略去模型權重載入訊息）：

```text
stopped: max_steps | steps: 2
```

當時 `state/agent.json` 的狀態：`steps: 2`、`status: "max_steps"`，trace 只有前兩步 `rag_search`、`get_power_status`。

## 2. 續跑到完成

```bash
uv run python -m app.main --resume
```

輸出（答案全文略，只留結尾與 trace）：

```text
--- trace (4 steps, status: done) ---
step 1: [-] rag_search -> allow | [{"text": "一，綠燈只看當天全台總量，不代表不會停電。第二，備轉容量率看不出電網問題：電送不送得到，要另外看電網韌性。第三，回答「會不會停電」時不能給
step 2: [-] get_power_status -> allow | {"records": [{"date": "2026-11-30", "net_capacity_萬瓩": 3876.1, "peak_load_萬瓩": 3
step 3: [-] get_power_trend -> allow | {"records": [{"date": "2026-11-24", "net_capacity_萬瓩": 4169.0, "peak_load_萬瓩": 3
step 4: [-] None -> verify | PASS
```

續跑後 `state/agent.json`：`status: done`、`steps: 4`，trace 為 `['rag_search', 'get_power_status', 'get_power_trend', None]`。前兩步沒有重跑（第 3 步直接接著查趨勢），答案包含 2026-11-24～11-30 七天趨勢（最低 19.1%、最高 30.2%，7/7 天綠燈）與來源。

注意：續跑沿用共用 Harness 迴圈繼續，不經過 Multi-Agent 編排器（編排器只接受新問題，不接受已存狀態），所以續跑新增的 trace 沒有 worker 標籤；存檔裡原有的 worker 標籤不受影響。

## 3. 沒有狀態檔時

```bash
uv run python -m app.main --resume --state /tmp/no-such-state.json
```

輸出：

```text
找不到狀態檔 /tmp/no-such-state.json：沒有可續跑的執行，請先跑一次再用 --resume。
```

結束碼 1，沒有偷偷重跑一次新的執行。

## 4. 上次已完成時

```bash
uv run python -m app.main --resume
```

輸出：

```text
上次執行已經完成（4 步），不用續跑。
```

結束碼 0，狀態檔步數維持 4 步，沒有重跑。

## 備註

- `state/agent.json` 與 `state/agent.trace.jsonl` 是執行時產生的檔案，不進版控；驗證完已刪除。
- 測試：`tests/test_state.py` 的 `test_resume_continues_from_saved_steps`（2 步存檔 → 續跑到 done，前兩步保留）、`test_resume_without_state_file`、`test_resume_done_state_does_not_rerun`。
