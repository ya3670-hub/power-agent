"""網頁 Demo（S6）：輸入框問一個問題，走完整 Agent 迴圈；儀表板看使用與系統數字。

FastAPI。GET / 問答頁，GET /dashboard 儀表板，
GET /api/stats 儀表板數字，POST /api/ask 跑迴圈。
用法：uv run uvicorn app.web:app --host 127.0.0.1 --port 8080
"""
from __future__ import annotations

import html
import os

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from agent.secrets import load_secrets

load_dotenv()  # 本機跑時讀專案根目錄的 .env（金鑰、端點、模型）
load_secrets()  # 正式環境改用 /run/secrets/* 檔案（X_FILE → X）

# 網頁 Demo 無人值守：預設 block 模式。危險工具請求（例如匯出摘要）在護欄
# 就直接擋下回 422，不進迴圈、不等人工確認，否則會卡住 server 的 worker。
# 明確設定 GUARD_MODE 時以設定為準；CLI 不走這裡，互動確認行為不變。
os.environ.setdefault("GUARD_MODE", "block")

from agent.guard import guard_question  # noqa: E402  # 同上
from agent.orchestrator import run  # noqa: E402  # .env 先讀，模組在 import 時讀環境變數
from app.stats import collect_stats  # noqa: E402  # 同上

DEMO_QUESTION = "2025-09-18 備轉為什麼這麼低？"
MAX_QUESTION_LEN = 500

PAGE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>台電供電變化歸因助手</title>
<style>
  body { font-family: sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; line-height: 1.6; color: #222; }
  h1 { font-size: 1.5em; }
  .note { color: #666; font-size: 0.9em; }
  form { display: flex; gap: 0.5em; margin: 1em 0; }
  input[type=text] { flex: 1; padding: 0.6em; font-size: 1em; }
  button { padding: 0.6em 1.2em; font-size: 1em; cursor: pointer; }
  .examples { margin: 0.5em 0 1em; font-size: 0.9em; }
  .examples a { color: #0645ad; cursor: pointer; margin-right: 1em; }
  #status { color: #666; }
  #answer { white-space: pre-wrap; background: #f6f6f6; border: 1px solid #ddd; padding: 1em; margin-top: 1em; }
  .badge { display: inline-block; padding: 0.1em 0.6em; border-radius: 0.5em; font-weight: bold; }
  .pass { background: #d6f5d6; color: #1a6b1a; }
  .fail { background: #fbdada; color: #8b1a1a; }
  table { border-collapse: collapse; width: 100%; margin-top: 1em; font-size: 0.9em; }
  th, td { border: 1px solid #ddd; padding: 0.4em 0.6em; text-align: left; vertical-align: top; }
  th { background: #f0f0f0; }
</style>
</head>
<body>
<h1>台電供電變化歸因助手</h1>
<p class="note">歸因與說明，不是台電官方工具。不保證是否停電，不給投資建議，不碰電網調度。數字來自台電與能源署公開資料，附來源。｜<a href="/dashboard">儀表板</a></p>
<form id="ask-form">
  <input type="text" id="question" value="__DEMO_QUESTION__" maxlength="500">
  <button type="submit">問 Agent</button>
</form>
<div class="examples">試試看：
  <a data-q="2025-09-18 備轉為什麼這麼低？">2025-09-18 為什麼這麼低？</a>
  <a data-q="2025-09-23 備轉為什麼這麼低？">2025-09-23 為什麼這麼低？</a>
  <a data-q="2026-01-22 備轉為什麼這麼低？">2026-01-22 為什麼這麼低？</a>
</div>
<p id="status"></p>
<div id="result" hidden>
  <p>狀態：<span id="run-status"></span>｜步數：<span id="run-steps"></span>｜驗證：<span id="verify"></span></p>
  <div id="answer"></div>
  <h2>執行軌跡</h2>
  <table>
    <thead><tr><th>步驟</th><th>分工</th><th>工具</th><th>判定</th><th>結果開頭</th></tr></thead>
    <tbody id="trace"></tbody>
  </table>
</div>
<script>
const form = document.getElementById('ask-form');
const input = document.getElementById('question');
const status = document.getElementById('status');
const result = document.getElementById('result');
document.querySelectorAll('.examples a').forEach(a => {
  a.addEventListener('click', () => { input.value = a.dataset.q; input.focus(); });
});
form.addEventListener('submit', async (e) => {
  e.preventDefault();
  const question = input.value.trim();
  if (!question) return;
  status.textContent = '執行中…';
  result.hidden = true;
  try {
    const res = await fetch('/api/ask', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({question}),
    });
    const data = await res.json();
    if (!res.ok) { status.textContent = '錯誤：' + (data.error || res.status); return; }
    status.textContent = '';
    document.getElementById('run-status').textContent = data.status;
    document.getElementById('run-steps').textContent = data.steps;
    const v = document.getElementById('verify');
    v.textContent = data.verify;
    v.className = 'badge ' + (data.verify === 'PASS' ? 'pass' : 'fail');
    document.getElementById('answer').textContent = data.answer;
    document.getElementById('trace').innerHTML = data.trace.map(t =>
      `<tr><td>${t.step}</td><td>${t.worker ?? '—'}</td><td>${t.tool ?? '—'}</td><td>${t.verdict}</td><td></td></tr>`
    ).join('');
    document.querySelectorAll('#trace tr').forEach((row, i) => {
      row.children[4].textContent = data.trace[i].result_start || '';
    });
    result.hidden = false;
  } catch (err) {
    status.textContent = '錯誤：' + err;
  }
});
</script>
</body>
</html>
"""


DASHBOARD_PAGE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>儀表板 — 台電供電變化歸因助手</title>
<style>
  body { font-family: sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; line-height: 1.6; color: #222; }
  h1 { font-size: 1.5em; }
  h2 { font-size: 1.2em; margin-top: 1.5em; }
  .note { color: #666; font-size: 0.9em; }
  .cards { display: flex; flex-wrap: wrap; gap: 0.8em; margin: 1em 0; }
  .card { border: 1px solid #ddd; background: #f6f6f6; padding: 0.8em 1em; min-width: 10em; }
  .card .big { font-size: 1.6em; font-weight: bold; }
  .card .label { color: #666; font-size: 0.9em; }
  .badge { display: inline-block; padding: 0.1em 0.6em; border-radius: 0.5em; font-weight: bold; }
  .ok { background: #d6f5d6; color: #1a6b1a; }
  .bad { background: #fbdada; color: #8b1a1a; }
  table { border-collapse: collapse; width: 100%; margin-top: 0.5em; font-size: 0.9em; }
  th, td { border: 1px solid #ddd; padding: 0.4em 0.6em; text-align: left; vertical-align: top; }
  th { background: #f0f0f0; }
  svg { width: 100%; height: auto; border: 1px solid #ddd; background: #fff; }
  .lamp-green { color: #1a6b1a; } .lamp-yellow { color: #8a6d00; } .lamp-orange { color: #b35400; }
</style>
</head>
<body>
<h1>儀表板</h1>
<p class="note">使用數字與系統數字，全部從每日電力紀錄、執行日誌與評估結果檔讀出來。｜<a href="/">回問 Agent</a></p>
<p id="status">載入中…</p>

<h2>最新供電</h2>
<div class="cards" id="latest-cards"></div>

<h2>資料範圍</h2>
<p id="coverage"></p>
<p id="lamps"></p>

<h2>備轉容量率趨勢</h2>
<div id="chart"></div>
<p class="note">虛線是燈號門檻：10%（綠／黃分界）、6%（黃／橘分界）。這裡是日尖峰數字，夜尖峰另外看異常紀錄。</p>

<h2>問答統計</h2>
<p id="query-total"></p>
<table>
  <thead><tr><th>時間</th><th>問題</th><th>狀態</th><th>步數</th><th>工具</th></tr></thead>
  <tbody id="recent"></tbody>
</table>
<p id="tool-counts"></p>

<h2>系統狀態</h2>
<div class="cards" id="system-cards"></div>
<script>
function badge(ok, text) {
  return '<span class="badge ' + (ok ? 'ok' : 'bad') + '">' + text + '</span>';
}
function lampClass(lamp) {
  return {'綠燈': 'lamp-green', '黃燈': 'lamp-yellow', '橘燈': 'lamp-orange'}[lamp] || '';
}
function drawChart(series) {
  const W = 860, H = 220, PAD = 30;
  const rates = series.map(p => p[1]).filter(v => typeof v === 'number');
  const max = Math.max(10, Math.ceil(Math.max(...rates) / 5) * 5);
  const x = i => PAD + (W - PAD * 2) * i / (series.length - 1);
  const y = v => H - PAD - (H - PAD * 2) * v / max;
  const pts = series.map((p, i) => x(i).toFixed(1) + ',' + y(p[1]).toFixed(1)).join(' ');
  const line = v => '<line x1="' + PAD + '" y1="' + y(v) + '" x2="' + (W - PAD) + '" y2="' + y(v) +
    '" stroke="#999" stroke-dasharray="4,4" /><text x="' + (W - PAD + 2) + '" y="' + (y(v) + 4) +
    '" font-size="11" fill="#666">' + v + '%</text>';
  return '<svg viewBox="0 0 ' + W + ' ' + H + '">' +
    line(10) + line(6) +
    '<polyline points="' + pts + '" fill="none" stroke="#0645ad" stroke-width="1.5" />' +
    '<text x="' + PAD + '" y="' + (H - 8) + '" font-size="11" fill="#666">' + series[0][0] + '</text>' +
    '<text x="' + (W - PAD - 70) + '" y="' + (H - 8) + '" font-size="11" fill="#666">' + series[series.length - 1][0] + '</text>' +
    '</svg>';
}
fetch('/api/stats').then(r => r.json()).then(data => {
  document.getElementById('status').textContent = '';
  const d = data.daily, q = data.queries, e = data.eval, h = data.health;
  const latest = d.latest;
  document.getElementById('latest-cards').innerHTML =
    '<div class="card"><div class="big">' + (latest ? latest.date : '—') + '</div><div class="label">最新日期</div></div>' +
    '<div class="card"><div class="big">' + (latest ? latest.reserve_rate_pct + '%' : '—') + '</div><div class="label">備轉容量率</div></div>' +
    '<div class="card"><div class="big">' + (latest ? latest.reserve_萬瓩 + ' 萬瓩' : '—') + '</div><div class="label">備轉容量</div></div>' +
    '<div class="card"><div class="big">' + (latest ? latest.peak_load_萬瓩 + ' 萬瓩' : '—') + '</div><div class="label">尖峰負載</div></div>' +
    '<div class="card"><div class="big ' + lampClass(latest && latest.lamp) + '">' + (latest ? latest.lamp : '—') + '</div><div class="label">燈號</div></div>';
  document.getElementById('coverage').textContent =
    '每日紀錄 ' + d.count + ' 筆，' + d.start_date + ' 至 ' + d.end_date +
    '（來源：' + (d.source === 'mongodb' ? 'MongoDB' : 'JSON 檔案') + '；日尖峰數字）。';
  document.getElementById('lamps').textContent = '燈號分布：' +
    Object.entries(d.lamp_counts).map(([k, v]) => k + ' ' + v + ' 天').join('、');
  document.getElementById('chart').innerHTML = d.series.length ? drawChart(d.series) : '沒有趨勢資料。';
  if (!q.mongo_ok) {
    document.getElementById('query-total').textContent = '執行日誌：MongoDB 連不上，看不到問答紀錄。';
    document.getElementById('recent').innerHTML = '';
    document.getElementById('tool-counts').textContent = '';
  } else {
    document.getElementById('query-total').textContent = '累計執行 ' + q.total + ' 次。';
    document.getElementById('recent').innerHTML = q.recent.map(r =>
      '<tr><td>' + r.timestamp.slice(0, 19).replace('T', ' ') + '</td><td></td><td>' + r.status +
      '</td><td>' + r.steps + '</td><td>' + r.tools.join('、') + '</td></tr>').join('');
    document.querySelectorAll('#recent tr').forEach((row, i) => {
      row.children[1].textContent = q.recent[i].question;
    });
    document.getElementById('tool-counts').textContent = '工具使用次數：' +
      Object.entries(q.tool_counts).map(([k, v]) => k + ' ' + v + ' 次').join('、');
  }
  document.getElementById('system-cards').innerHTML =
    '<div class="card"><div class="big">' + (e.ran ? e.correct + '/' + e.total : '尚未執行') +
    '</div><div class="label">評估（' + (e.ran ? e.file + '，' + e.version : '沒有結果檔') + '）</div></div>' +
    '<div class="card"><div class="big">' + data.tests.count + '</div><div class="label">測試函式（tests/）</div></div>' +
    '<div class="card"><div class="big">' + badge(h.qdrant, h.qdrant ? '通' : '不通') +
    '</div><div class="label">Qdrant 向量庫</div></div>' +
    '<div class="card"><div class="big">' + badge(h.mongo, h.mongo ? '通' : '不通') +
    '</div><div class="label">MongoDB</div></div>';
}).catch(err => {
  document.getElementById('status').textContent = '載入失敗：' + err;
});
</script>
</body>
</html>
"""


def _verify_from_trace(trace: list) -> str:
    """從 trace 找 verify 那一步的結果（PASS 或 FAIL: 原因）。"""
    for entry in reversed(trace):
        if entry.get("verdict") == "verify":
            return entry.get("result_start", "") or "PASS"
    return ""


def _clean_trace(trace: list) -> list:
    """trace 只留頁面要顯示的欄位，避免把內部狀態原樣送出。"""
    return [{"step": t.get("step"), "worker": t.get("worker"),
             "tool": t.get("tool"),
             "verdict": t.get("verdict"), "result_start": t.get("result_start", "")}
            for t in trace]


app = FastAPI(title="台電供電變化歸因助手")


class AskIn(BaseModel):
    """問答請求：一個問題字串。"""

    question: str


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def ask_page() -> str:
    return PAGE.replace("__DEMO_QUESTION__", html.escape(DEMO_QUESTION, quote=True))


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page() -> str:
    return DASHBOARD_PAGE


@app.get("/api/stats", response_model=None)
def stats() -> dict | JSONResponse:
    try:
        return collect_stats()
    except Exception as e:  # 統計出錯回 500，不要讓 server 當掉
        return JSONResponse(status_code=500, content={"error": f"{type(e).__name__}: {e}"})


@app.post("/api/ask", response_model=None)
def ask(q: AskIn) -> dict | JSONResponse:
    question = q.question.strip()
    if not question:
        return JSONResponse(status_code=400, content={"error": "question is empty"})
    if len(question) > MAX_QUESTION_LEN:
        return JSONResponse(status_code=400, content={"error": "question too long"})
    verdict, reason = guard_question(question)  # 先過護欄：可疑輸入依模式記錄或擋下
    if verdict == "block":
        return JSONResponse(status_code=422, content={"error": reason})
    if verdict == "log-only":
        print(f"[guard] {reason}：{question[:40]}")
    try:
        result = run(question)  # 走與 CLI 相同的迴圈
    except Exception as e:  # 迴圈出錯也要回 500，不要讓 server 當掉
        return JSONResponse(status_code=500, content={"error": f"{type(e).__name__}: {e}"})
    return {
        "question": question,
        "answer": result["answer"],
        "steps": result["steps"],
        "status": result["status"],
        "verify": _verify_from_trace(result["trace"]),
        "trace": _clean_trace(result["trace"]),
    }


def main() -> None:
    host = os.environ.get("WEB_HOST", "0.0.0.0")
    port = int(os.environ.get("WEB_PORT", "8080"))
    print(f"網頁 Demo 在跑：http://127.0.0.1:{port}/（Ctrl+C 停止）")
    uvicorn.run("app.web:app", host=host, port=port)


if __name__ == "__main__":
    main()
