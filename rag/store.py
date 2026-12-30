"""RAG store（S2）：Qdrant server 連線與查詢。

collection `power_rag`，向量 384 維、距離 Cosine。
Qdrant server 位置讀環境變數 QDRANT_URL，預設 http://localhost:6333；
compose 裡 app 服務設 QDRANT_URL=http://qdrant:6333。
embedding 用多語模型 paraphrase-multilingual-MiniLM-L12-v2（384 維，
sentence-transformers，繁中查詢比英文模型準）；沒裝 sentence-transformers 時拋錯，
Qdrant 沒有內建 embedding，請用 `uv sync --extra rag` 安裝（見 pyproject.toml）。
換模型必須重建索引（`uv run python rag/ingest.py`），
且建索引與查詢要在同一個環境做。

檢索是混合檢索：向量相似度 + 中文關鍵字（字元 bigram + 日期／數字精確比對），
兩路分數各自歸一化到 0–1 後等權相加。關鍵字一路補上「字面要一樣」的查詢
（日期、燈號、百分比），語料只有一百多個 chunk，成本可忽略。

歸因問題（問為什麼／原因，加上日期）另外加權：chunk 日期在問題日期前 10 天內
時依遠近加分（1–3 天 +8，4–10 天 +4），同時含原因詞（故障、破管、氣爆、安檢、
停機、大修、歲修、跳機、跳脫、除役）的 chunk 再 +10。沒有原因詞的數字 chunk
不加分；日期在問題日期之後、或超過 10 天的事件段落也不加分。這樣事件
段落不會被數字 chunk 擠出前 3 名，路由器也不必再補原因詞。

注意：本機環境變數 NO_PROXY 含有 `[::1]` 這類寫法，httpx 解析會報錯；
建 embedding 模型前先把 NO_PROXY 改成 httpx 能解析的寫法。
"""
from __future__ import annotations

import os
import re
from datetime import date as _date

# httpx 無法解析 NO_PROXY 裡的 `[::1]`、`[fd8b:...]`，先改成安全寫法。
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = "localhost,127.0.0.1"

COLLECTION_NAME = "power_rag"
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")
EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
VECTOR_SIZE = 384

_embedder = None


def _get_embedder():
    """sentence-transformers 模型（單例）；沒裝時拋清楚的錯。"""
    global _embedder
    if _embedder is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise RuntimeError(
                "RAG 需要 sentence-transformers（Qdrant 沒有內建 embedding）："
                "請跑 `uv sync --extra rag` 安裝（見 pyproject.toml 的 rag extra）。"
            ) from e
        _embedder = SentenceTransformer(EMBEDDING_MODEL)
    return _embedder


def encode(texts: list) -> list:
    """把文字清單編成向量（已正規化，cosine 距離直接用內積）。"""
    model = _get_embedder()
    vectors = model.encode(texts, normalize_embeddings=True)
    return [v.tolist() for v in vectors]


_DATE_RE = re.compile(r"(\d{4})[年\-/](\d{1,2})[月\-/](\d{1,2})")
_TERM_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[0-9]+(?:\.[0-9]+)?%?")

# 歸因問題的判斷詞（問為什麼／原因）與事件段落的原因詞。
_ATTRIBUTION_KEYWORDS = ("為什麼", "為何", "原因", "怎麼掉", "怎麼降", "怎麼會")
_REASON_WORDS = ("故障", "破管", "跳機", "跳脫", "大修", "歲修",
                 "氣爆", "安檢", "停機", "除役")
# 歸因加權：chunk 日期在問題日期前 1–3 天、4–10 天的加分，含原因詞的加分。
_PROXIMITY_NEAR = 8
_PROXIMITY_FAR = 4
_CAUSE_BONUS = 10


def _parse_date(date_str: str):
    """YYYY-MM-DD 轉 date；失敗回傳 None。"""
    try:
        return _date.fromisoformat(date_str)
    except ValueError:
        return None


def _client():
    """Qdrant server 連線（第一次呼叫時才 import qdrant_client）。"""
    from qdrant_client import QdrantClient

    return QdrantClient(url=QDRANT_URL)


def _collection_points() -> tuple:
    """讀回全部 chunk（照 id 排序），回傳 (docs, metas)。

    還沒建索引時拋錯，由呼叫端決定備援。
    """
    client = _client()
    docs, metas = [], []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=COLLECTION_NAME,
            limit=1000,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for p in points:
            docs.append((int(p.id), p.payload.get("text", "")))
            metas.append((int(p.id), {
                "file": p.payload.get("file", ""),
                "source": p.payload.get("source", ""),
                "date": p.payload.get("date", ""),
            }))
        if offset is None:
            break
    docs.sort(key=lambda t: t[0])
    metas.sort(key=lambda t: t[0])
    return [d for _, d in docs], [m for _, m in metas]


def _bigrams(text: str) -> set:
    """字元 bigram：去空白與標點，中文逐字、英文數字整段保留。"""
    clean = re.sub(r"\s+", "", text)
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _keyword_rank(q: str, docs: list, metas: list) -> dict:
    """關鍵字一路：回傳 {chunk 下標: 分數}。

    分數 = bigram 命中數 + 詞彙精確命中（每詞 +3）+ 日期命中（+10）。
    歸因問題（為什麼／原因＋日期）再加兩項：chunk 日期在問題日期前 10 天內時
    依遠近加分（1–3 天 +8，4–10 天 +4），同時含原因詞的 chunk 再 +10；
    沒有原因詞的數字 chunk 不加分。
    """
    q_bi = _bigrams(q)
    q_terms = set(_TERM_RE.findall(q))
    q_date = _DATE_RE.search(q)
    q_date_norm = ""
    q_day = None
    if q_date:
        q_date_norm = f"{q_date.group(1)}-{int(q_date.group(2)):02d}-{int(q_date.group(3)):02d}"
        q_day = _parse_date(q_date_norm)
    is_attribution = bool(q_day) and any(kw in q for kw in _ATTRIBUTION_KEYWORDS)
    scores: dict = {}
    for i, doc in enumerate(docs):
        s = len(q_bi & _bigrams(doc))
        for t in q_terms:
            if len(t) >= 2 and t in doc:
                s += 3
        chunk_date = (metas[i] or {}).get("date", "")
        if q_date_norm and chunk_date == q_date_norm:
            s += 10
        if is_attribution and chunk_date:
            chunk_day = _parse_date(chunk_date)
            if chunk_day is not None:
                delta = (q_day - chunk_day).days
                if 1 <= delta <= 3:
                    s += _PROXIMITY_NEAR
                elif 4 <= delta <= 10:
                    s += _PROXIMITY_FAR
                if 0 <= delta <= 10 and any(w in doc for w in _REASON_WORDS):
                    s += _CAUSE_BONUS
        scores[i] = s
    return scores


def query(q: str, top_k: int = 3) -> list:
    """混合檢索，回傳 [{"text", "source", "score"}]，score 越高越相關。

    score = 0.5 × 向量相似度（cosine，歸一化）+ 0.5 × 關鍵字分數（歸一化）。
    Qdrant 沒建索引或連不上時拋錯，呼叫端（agent/tools/rag_search.py）再走備援語料。
    """
    docs, metas = _collection_points()
    if not docs:
        return []
    q_vec = encode([q])[0]
    res = _client().query_points(
        collection_name=COLLECTION_NAME,
        query=q_vec,
        limit=len(docs),
        with_payload=False,
    )
    dense_sim = {int(p.id): max(0.0, float(p.score)) for p in res.points}
    kw_scores = _keyword_rank(q, docs, metas)
    max_kw = max(kw_scores.values()) or 1
    max_dense = max(dense_sim.values()) or 1
    fused = {}
    for i in range(len(docs)):
        fused[i] = round(
            0.5 * dense_sim.get(i, 0.0) / max_dense
            + 0.5 * kw_scores[i] / max_kw, 4)
    order = sorted(range(len(docs)), key=lambda i: fused[i], reverse=True)
    out = []
    for i in order[:top_k]:
        meta = metas[i] or {}
        out.append({
            "text": docs[i],
            "source": meta.get("source", meta.get("file", "rag/corpus")),
            "score": fused[i],
        })
    return out


def count() -> int:
    """collection 目前 chunk 數（還沒建索引時回傳 0）。"""
    try:
        return _client().count(collection_name=COLLECTION_NAME).count
    except Exception:
        return 0
