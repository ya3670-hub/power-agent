#!/usr/bin/env bash
# 一鍵檢查：py_compile、pytest、eval、ingest 後的 chunk 數檢查、
# docker compose config、文件存在檢查。每項印 PASS/FAIL/SKIP。
# 跑之前：Qdrant server 要在跑（docker compose up -d qdrant，或本機執行檔跑在
# 127.0.0.1:6333）；mongod 要在跑（沒跑時 Mongo 測試自動跳過）。
# 用法：bash scripts/check_all.sh（從專案根目錄或任意位置跑都行）
# Python 一律用 `uv run python`（uv 會用專案 .venv，缺套件時自動同步）。
set -u
cd "$(dirname "$0")/.."

PY="uv run python"
QDRANT_URL="${QDRANT_URL:-http://localhost:6333}"
PASS=0
FAIL=0
SKIP=0

ok()   { echo "PASS: $1"; PASS=$((PASS+1)); }
bad()  { echo "FAIL: $1（詳見 /tmp/check_all_last.log）"; FAIL=$((FAIL+1)); }
skip() { echo "SKIP: $1"; SKIP=$((SKIP+1)); }

run() { # run <名稱> <shell 指令>
  local name="$1" cmd="$2"
  if bash -c "$cmd" > /tmp/check_all_last.log 2>&1; then ok "$name"; else bad "$name"; fi
}

# 0. Qdrant 健康檢查（先確認向量庫在跑，後面幾項才有意義）
if $PY -c "import urllib.request; urllib.request.urlopen('$QDRANT_URL/healthz', timeout=5)" > /tmp/check_all_last.log 2>&1; then
  ok "Qdrant server 在跑（$QDRANT_URL/healthz）"
else
  bad "Qdrant server 在跑（$QDRANT_URL/healthz）"
  echo "  先跑 docker compose up -d qdrant，或把本機 Qdrant 執行檔跑在 127.0.0.1:6333。"
fi

# 1. 編譯檢查（全部 .py，排除 .venv）
run "py_compile（全部 .py）" \
  "find . -path ./.venv -prune -o -name '*.py' -print | xargs $PY -m py_compile"

# 2. Lint（ruff，依 Lab 03 順序在 pytest 之前）
run "ruff check" \
  "uv run ruff check ."

# 3. 測試
run "pytest（172 題）" \
  "QDRANT_URL=$QDRANT_URL $PY -m pytest -q"

# 4. 評估（20 題，確定性基線 20/20 門檻；只防退化，Step 6a 修好 A8–A12 與 A19 後調到 20/20）
run "eval（20 題，基線 20/20）" \
  "QDRANT_URL=$QDRANT_URL $PY eval/run_eval.py --output eval/results/check-all.json --min-accuracy 1.00"

# 5. 重建索引並檢查 chunk 數（語料 10 篇：Step 8 刪了供需報告與每日摘要後為 15）
run "ingest 後 chunk 數 = 15" \
  "QDRANT_URL=$QDRANT_URL $PY rag/ingest.py && QDRANT_URL=$QDRANT_URL $PY -c \"from rag.store import count; raise SystemExit(0 if count() == 15 else 1)\""

# 6. compose 檔驗證（這台沒有 Docker 時跳過，推上 GitHub 後由 CI 檢查）
if command -v docker > /dev/null 2>&1; then
  run "docker compose config" "docker compose config -q"
else
  skip "docker compose config（這台沒有 Docker，推上 GitHub 後由 CI 檢查）"
fi

# 7. 文件存在檢查
run "文件存在（README、AGENTS、docs、compose、Dockerfile、CI）" \
  "for f in README.md AGENTS.md pyproject.toml uv.lock .python-version docs/REQUIREMENTS.md docs/EVAL.md docs/GOVERNANCE.md docs/AI_USAGE.md docs/SCORING.md docs/TESTING.md compose.yaml Dockerfile Dockerfile.mcp .github/workflows/ci.yml; do test -f \"\$f\" || exit 1; done"

echo "----"
echo "結果：PASS ${PASS}，FAIL ${FAIL}，SKIP ${SKIP}"
echo "要人工做的事："
echo "1. S3 自我改進：接上 LLM 後，照 docs/EVAL.md 的 S3 程序跑（記錄失敗案例 → 改 Skill → 同一份評估集重跑 → 前後對照表）。"
echo "2. S6 網頁版 Demo 截圖：跑 uv run uvicorn app.web:app --host 127.0.0.1 --port 8080 開 http://127.0.0.1:8080，問 Demo 題、截圖存 docs/evidence/demo-screenshot.png。"
echo "3. CI 上線檢查：推上 GitHub 後看 Actions 綠燈，截圖存 docs/evidence/ci-green.png。"
[ "$FAIL" -eq 0 ] || exit 1
