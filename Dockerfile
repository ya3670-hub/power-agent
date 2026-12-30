# 建置階段：有 uv，負責裝套件；執行階段不帶 uv。
FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim AS builder
# 複製而非連結套件，.venv 才能整份搬到執行階段。
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
# 先只裝相依：pyproject.toml / uv.lock 沒變就直接命中快取。
# --frozen 照 uv.lock 裝；--no-dev 不裝 pytest；RAG 用的 torch 不裝進 image
#（體積大；沒裝時 RAG 拋錯、改走備援語料，見 pyproject.toml 的 rag extra）。
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --frozen --no-dev --python /usr/local/bin/python
# 再放程式碼：改程式只會重跑這一層。
COPY . /app

# 執行階段：乾淨的 slim，不帶 uv 與快取；以非 root 使用者執行。
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
# 不用 root 跑：建專用使用者並把 /app 交給它。
RUN useradd -m appuser
COPY --from=builder --chown=appuser:appuser /app /app
USER appuser
EXPOSE 8080
# web 服務的健康檢查（compose 的 web healthcheck 用同一支端點；app 是一次性 CLI，跑完就結束）。
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"
# 一次性 CLI：跑預設 Demo 題目、印出答案與 trace 後結束。
CMD [".venv/bin/python", "-m", "app.main"]
