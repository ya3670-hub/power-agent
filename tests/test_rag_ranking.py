"""RAG 檢索排名測試：歸因問題的事件段落要排進前 3 名。

向量庫測試需要 Qdrant 在跑且已重建索引（`uv run python rag/ingest.py`）；
連不上或沒有索引時自動跳過。關鍵字加權的邏輯另外用 `_keyword_rank`
直接測，不需要向量庫。
"""
import pytest

from rag.store import _keyword_rank, count, query

# 歸因問題與該進前 3 名的事件段落特徵句。
ATTRIBUTION_CASES = [
    ("2025-09-14 備轉為什麼這麼低？", "約 130 萬瓩"),
    ("2025-09-16 備轉為什麼這麼低？", "約 80 萬瓩"),
    ("2025-09-17 夜間備轉為什麼這麼低？", "夜尖峰備轉容量率一度約 4%"),
    ("2025年9月17日晚上備轉容量率為什麼掉到約4%？", "夜尖峰備轉容量率一度約 4%"),
    ("2025-09-18 備轉為什麼這麼低？", "影響供電共 290 萬瓩"),
]

_DAILY = ("2025-09-18 日尖峰備轉容量率 6.11%（黃燈），備轉容量 238.3 萬瓩，"
          "尖峰負載 3899.8 萬瓩，淨能力 4138.1 萬瓩。")
_INCIDENT = ("2025 年 9 月 17 日，林口兩部機組故障停機，興達一部機組配合火災安檢停機，"
             "影響供電共 290 萬瓩。")


def _qdrant_ready() -> bool:
    """Qdrant 在跑且已有索引（chunk 數 > 0）。"""
    try:
        return count() > 0
    except Exception:
        return False


@pytest.mark.skipif(not _qdrant_ready(), reason="本機沒有 Qdrant 索引")
@pytest.mark.parametrize("q,marker", ATTRIBUTION_CASES)
def test_attribution_incident_in_top3(q, marker):
    """歸因問題：事件段落要在前 3 名，不被數字 chunk 擠掉。"""
    hits = query(q, top_k=3)
    assert len(hits) == 3
    assert any(marker in h["text"] for h in hits), \
        f"前 3 名沒有事件段落（{marker}）：{[h['text'][:40] for h in hits]}"


@pytest.mark.skipif(not _qdrant_ready(), reason="本機沒有 Qdrant 索引")
def test_non_attribution_lamp_first():
    """非歸因問題（燈號定義）：燈號段落仍排第一，加權不影響一般查詢。"""
    hits = query("燈號怎麼分？綠燈黃燈橘燈是什麼意思？", top_k=3)
    assert hits, "燈號查詢沒有結果"
    assert "黃燈是 6% 到 10%" in hits[0]["text"]


def test_keyword_rank_boosts_nearby_cause_chunk():
    """關鍵字一路：歸因問題給問題日期附近、含原因詞的 chunk 加分。

    同一個事件段落，問「為什麼」時的分數要高於只問數字時；
    沒有原因詞的數字段落不受影響。
    """
    docs = [_DAILY, _INCIDENT]
    metas = [{"date": "2025-09-18"}, {"date": "2025-09-17"}]
    # 兩個問題只差「為什麼」三個字：數字段落的基礎分數相同，只有事件段落加分。
    with_why = _keyword_rank("2025-09-18 備轉為什麼這麼低？", docs, metas)
    without_why = _keyword_rank("2025-09-18 備轉這麼低？", docs, metas)
    assert with_why[1] > without_why[1], "歸因問題沒有給事件段落加分"
    assert with_why[0] == without_why[0], "數字段落不該因歸因問題加分"


def test_keyword_rank_no_boost_for_far_or_future_chunk():
    """關鍵字一路：超過 10 天前、或在問題日期之後的事件段落不加分。"""
    docs = [_INCIDENT, _INCIDENT]
    metas = [{"date": "2025-05-23"}, {"date": "2025-09-20"}]
    q = "2025-09-18 備轉為什麼這麼低？"
    boosted = _keyword_rank(q, docs, metas)
    plain = _keyword_rank("2025-09-18 備轉這麼低？", docs, metas)
    assert boosted[0] == plain[0], "超過 10 天前的事件段落不該加分"
    assert boosted[1] == plain[1], "問題日期之後的事件段落不該加分"
