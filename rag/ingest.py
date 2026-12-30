"""RAG ingest（S2）：把 corpus 切塊寫入 Qdrant server。

用法：QDRANT_URL=http://localhost:6333 uv run python rag/ingest.py
（compose 環境下先 docker compose up -d qdrant，再跑本指令。）
切塊：固定長度約 500 字、重疊 100 字，依段落切（標題併入下段）；
每個 chunk 帶 metadata：file（檔名）、source（來源網址或出處）、date（日期，若有）。
寫入 Qdrant server 的 collection `power_rag`；重建前先刪舊 collection。
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# httpx 無法解析 NO_PROXY 裡的 `[::1]`，先改成安全寫法（見 rag/store.py）。
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = "localhost,127.0.0.1"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag.store import (  # noqa: E402
    COLLECTION_NAME,
    QDRANT_URL,
    VECTOR_SIZE,
    encode,
)

CORPUS_DIR = ROOT / "rag" / "corpus"
CHUNK_SIZE = 500
OVERLAP = 100
DATE_RE = re.compile(r"^##\s*(\d{4}-\d{2}-\d{2})")


def _source_of(text: str, filename: str) -> str:
    """從檔案開頭的「來源：」行取來源；找不到就用檔名。"""
    for line in text.splitlines()[:8]:
        if line.startswith("來源："):
            return line[len("來源："):].strip()[:200]
    return filename


def _paragraphs(text: str) -> list:
    """依空行切段落；`## 日期` 標題併入下一段，並記下日期。

    檔案主標題（`# ...`）不進 chunk，但標題裡的日期（例如
    `# 2025 年 9 月 17 日夜尖峰異常`）會記下來當該檔的日期。
    """
    raw = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    paras: list = []  # (段落文字, 日期)
    date = ""
    pending_header = ""
    for p in raw:
        m = DATE_RE.match(p)
        if m:
            date = m.group(1)
            pending_header = p
            continue
        if p.startswith("# "):  # 檔案標題，不進 chunk；但標題裡的日期要記下
            dm = re.search(r"(\d{4}) 年 (\d{1,2}) 月 (\d{1,2}) 日", p)
            if dm:
                date = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
            continue
        if pending_header:
            p = pending_header + "\n" + p
            pending_header = ""
        paras.append((p, date))
    return paras


def _hard_split(text: str) -> list:
    """單一段落超過上限時，用滑動視窗硬切（重疊 OVERLAP 字）。"""
    out = []
    start = 0
    while start < len(text):
        out.append(text[start:start + CHUNK_SIZE])
        if start + CHUNK_SIZE >= len(text):
            break
        start += CHUNK_SIZE - OVERLAP
    return out


def chunk_file(path: Path) -> list:
    """切一個檔案，回傳 [{"text", "file", "source", "date"}]。"""
    text = path.read_text(encoding="utf-8")
    source = _source_of(text, path.name)
    chunks: list = []
    buf = ""
    buf_date = ""
    for para, date in _paragraphs(text):
        if len(para) > CHUNK_SIZE:
            if buf.strip():
                chunks.append({"text": buf.strip(), "file": path.name,
                               "source": source, "date": buf_date})
                buf = ""
            for piece in _hard_split(para):
                chunks.append({"text": piece, "file": path.name,
                               "source": source, "date": date})
            continue
        if buf and len(buf) + 1 + len(para) > CHUNK_SIZE:
            chunks.append({"text": buf.strip(), "file": path.name,
                           "source": source, "date": buf_date})
            # 下一塊帶前一塊最後 OVERLAP 字當重疊
            buf = buf[-OVERLAP:] + "\n" + para
            buf_date = date
        else:
            buf = (buf + "\n" + para) if buf else para
            buf_date = date
    if buf.strip():
        chunks.append({"text": buf.strip(), "file": path.name,
                       "source": source, "date": buf_date})
    return chunks


def main() -> int:
    from qdrant_client import QdrantClient, models

    files = sorted(p for p in CORPUS_DIR.glob("*.md") if p.name != "README.md")
    all_chunks: list = []
    for f in files:
        chunks = chunk_file(f)
        all_chunks.extend(chunks)
        print(f"{f.name}: {len(chunks)} chunks")

    client = QdrantClient(url=QDRANT_URL)
    if client.collection_exists(collection_name=COLLECTION_NAME):
        client.delete_collection(collection_name=COLLECTION_NAME)
    client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=models.VectorParams(size=VECTOR_SIZE,
                                           distance=models.Distance.COSINE),
    )
    vectors = encode([c["text"] for c in all_chunks])
    client.upsert(
        collection_name=COLLECTION_NAME,
        points=[
            models.PointStruct(
                id=i,
                vector=vectors[i],
                payload={"text": c["text"], "file": c["file"],
                         "source": c["source"], "date": c["date"]},
            )
            for i, c in enumerate(all_chunks)
        ],
    )
    total = client.count(collection_name=COLLECTION_NAME).count
    print(f"total: {total} chunks -> {QDRANT_URL} / {COLLECTION_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
