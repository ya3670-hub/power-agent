"""RAG 檢索工具（S2）：查向量庫，回傳片段 + 來源。

先查 Qdrant（rag/store.py）；向量庫沒建索引或連不上時，才走備援語料，
備援結果的來源會標「（備援，未走向量庫）」。備援語料每條都只寫查證過的事實。
"""
from __future__ import annotations

# 已查證的備援語料（Qdrant 不可用時才用；正式 RAG 入庫後仍保留當備援）。
_FALLBACK_CORPUS = [
    {"keywords": ("停電", "保證"),
     "text": "2022 年 3 月 3 日上午 9 時，系統備轉容量率 24.61%（綠燈），仍因興達電廠開關場事故造成全台 549 萬戶停電，損失約 1,050 萬瓩。綠燈只看當天全台總量，不代表不會停電。",
     "source": "經濟部 303 停電事故檢討報告"},
    {"keywords": ("夜尖峰", "晚上", "夜間"),
     "text": "夜尖峰（太陽下山後）是一天最緊的時段：太陽光電入夜歸零，冷氣與工廠用電仍在；2026 年夏天夜尖峰估超過 3,800 萬瓩。",
     "source": "台電；經濟部新聞"},
    {"keywords": ("燈號", "黃燈", "橘燈", "紅燈", "黑燈"),
     "text": "燈號門檻（台電公開定義）：綠燈備轉 10% 以上；黃燈 6–10%；橘燈 6% 以下；紅燈備轉低於 90 萬瓩；黑燈低於 50 萬瓩。",
     "source": "台電公開定義"},
]


def _fallback(query: str, k: int) -> list:
    """備援：關鍵字比對已查證語料，命中就回傳，並標示為備援。"""
    hits = [e for e in _FALLBACK_CORPUS
            if any(word in query for word in e["keywords"])]
    if hits:
        return [{"text": e["text"], "source": e["source"] + "（備援，未走向量庫）"}
                for e in hits[:k]]
    return [{
        "text": "歸因項目：備轉容量率、備轉容量、尖峰負載、淨供電能力、機組出力變動、"
                "計畫性停機排程、故障事件。",
        "source": "docs/REQUIREMENTS.md（歸因項目）（備援，未走向量庫）",
    }]


def search(query: str, k: int = 3) -> list:
    """查 RAG：先走 Qdrant 向量庫；失敗才走備援語料。"""
    try:
        from rag.store import query as qdrant_query

        hits = qdrant_query(query, top_k=k)
        if hits:
            return hits
    except Exception:
        pass
    return _fallback(query, k)
