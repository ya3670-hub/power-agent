"""組裝最終答案：歸因問題用三段式，其餘問題沿用舊的轉述寫法。

歸因三段（固定順序）：數據顯示／可能原因與出處／查不到的部分。
沒有來源的原因只進「查不到的部分」，絕不進「可能原因」。
只用已查證的台電公開資料；資料還沒填入就說還沒載入，不編造備轉容量率、
用電量或發電佔比。每種答案最後加提醒和引用來源。
"""
from __future__ import annotations

import json
import re
from datetime import date as _date

_LAMP_ZH = {"green": "綠燈", "yellow": "黃燈", "orange": "橘燈",
            "red": "紅燈", "black": "黑燈"}

_DATE_HDR_RE = re.compile(r"^##\s*(\d{4}-\d{2}-\d{2})")
_DATE_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) 日尖峰備轉容量率")
_ORPHAN_RE = re.compile(r"^\d+(?:\.\d+)? 萬瓩。$")
_Q_DATE_RE = re.compile(r"(\d{4})[年\-/](\d{1,2})[月\-/](\d{1,2})")
_Q_MD_RE = re.compile(r"(\d{1,2})月(\d{1,2})日")
_DATE_TEXT_RE = re.compile(r"(\d{4})[年\-]\s*(\d{1,2})[月\-]\s*(\d{1,2})[日]?")
_MD_TEXT_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日")
# 仍在停機的結束日寫法：「安檢至 10 月」「至 2025 年 10 月 15 日」。
# 只有寫明結束日才算仍在停機；光寫「仍在安檢」「仍待換件」不算。
_STILL_END_RE = re.compile(r"[至到]\s*(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日|底)?")
_STILL_END_HYPHEN_RE = re.compile(r"[至到]\s*(\d{4})-(\d{1,2})-(\d{1,2})")
# 事件日期窗口：同日原因以段落最新日期在問題日期前 3 天內為準；
# 仍在停機的原因只認段落日期在 7 天內、且結束日涵蓋問題日期者。
_CAUSE_WINDOW_DAYS = 3
_ONGOING_WINDOW_DAYS = 7

_WEEKDAY_ZH = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")

_ATTRIBUTION_KEYWORDS = ("為什麼", "為何", "原因", "怎麼會", "怎麼掉", "怎麼降")
# RAG 事件段落的分類詞：機組名＋原因詞才算具名原因；背景說明不算當日出處。
_UNIT_TOKENS = ("林口", "興達", "大潭", "通霄", "台中", "大林", "核三", "和平",
                "嘉惠", "明潭", "立霧", "觀音", "協和", "麥寮", "星彰", "森霸",
                "國光", "長生", "谷關", "德基", "天輪", "青山", "馬鞍", "大觀")
_REASON_WORDS = ("故障", "破管", "跳機", "跳脫", "大修", "歲修", "氣爆", "安檢",
                 "停機", "除役")
_BACKGROUND_MARKERS = ("背景說明", "不是當日出處", "不是這兩天的當日出處",
                       "不是某一天的當日出處")
_NAMED_MW_RE = re.compile(r"(?:共|合計|影響供電共|約)\s*(\d+(?:\.\d+)?)\s*萬瓩")
_ANY_MW_RE = re.compile(r"(\d+(?:\.\d+)?)\s*萬瓩")


def _question_dates(question: str) -> set:
    """問題裡提到的日期：完整日期記成 YYYY-MM-DD，只有月日的記成 --MM-DD。"""
    dates = set()
    for y, m, d in _Q_DATE_RE.findall(question):
        dates.add(f"{y}-{int(m):02d}-{int(d):02d}")
    for m, d in _Q_MD_RE.findall(question):
        dates.add(f"--{int(m):02d}-{int(d):02d}")
    return dates


def _question_date(question: str) -> str:
    """問題裡的完整日期（YYYY-MM-DD）；只有月日或沒有日期時回傳空字串。"""
    m = _Q_DATE_RE.search(question)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def is_attribution_question(question: str) -> bool:
    """問題是不是在問歸因（為什麼／原因，加上日期或備轉）。"""
    return any(kw in question for kw in _ATTRIBUTION_KEYWORDS) and (
        bool(_question_date(question)) or "備轉" in question)


def _weekday(date_str: str) -> str:
    """YYYY-MM-DD 的星期幾（中文）；解析失敗回傳空字串。"""
    try:
        return _WEEKDAY_ZH[_date.fromisoformat(date_str).weekday()]
    except ValueError:
        return ""


def _parse_date(date_str: str):
    """YYYY-MM-DD 轉 date；失敗回傳 None。"""
    try:
        return _date.fromisoformat(date_str)
    except ValueError:
        return None


def _trim_rag_hit(text: str, question: str) -> str:
    """修整一段 RAG 段落，只留與問題有關的每日紀錄。

    日期開頭的一段是一天的數字；問題沒提到的日期整段拿掉（今天、趨勢的數字
    已由 MCP 工具提供，不必重複貼）。散文段落（303 案例、燈號定義）整段保留；
    切塊切出來的半截數字（例如「3614.2 萬瓩。」）拿掉。
    """
    wanted = _question_dates(question)
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _DATE_HDR_RE.match(line) or _DATE_LINE_RE.match(line)
        if m:
            d = m.group(1)
            if d in wanted or f"--{d[5:]}" in wanted:
                out.append(line)
            continue
        if _ORPHAN_RE.match(line):
            continue
        out.append(line)
    text = "\n".join(out)
    if len(text) > 600:  # 備援上限：在句號處截斷
        cut = text.rfind("。", 0, 600)
        text = text[:cut + 1] if cut > 0 else text[:600]
    return text


def _data_note() -> str:
    """資料尚未填入時的說明（骨架階段一定會用到）。"""
    return (
        "目前尚未載入已查證的台電資料（mcp_server/data/power_daily.json、"
        "unit_daily.json 仍為空佔位符），無法提供實際的備轉容量率、趨勢或機組變動數字。"
        "資料填入後，答案會附來源。"
    )


def _fmt_record(r: dict) -> str:
    line = (f"{r['date']}：備轉容量率 {r['reserve_rate_pct']}%（{r['lamp']}），"
            f"備轉容量 {r['reserve_萬瓩']} 萬瓩，尖峰負載 {r['peak_load_萬瓩']} 萬瓩。")
    if "anomaly" in r:
        line += f"異常：{r['anomaly']}"
    return line


def _fmt_decompose(d: dict) -> str:
    """數字拆解：當天數字 + 兩個基準日的變化與供需分攤。

    主要比較是上週同一天（同一星期幾），前一天只作次要比較：週五→週六
    的排程效應會讓淨能力單日掉 1,000 萬瓩以上，只看前一天會誤判。
    """
    out = [f"{d['date']}（{d.get('weekday', '')}）{d.get('peak_kind', '日尖峰')}："
           f"備轉容量率 {d['reserve_rate_pct']}%（{d.get('lamp', '')}），"
           f"備轉容量 {d['reserve_萬瓩']} 萬瓩，"
           f"尖峰負載 {d['peak_load_萬瓩']} 萬瓩，"
           f"淨能力 {d['net_capacity_萬瓩']} 萬瓩。"]
    labels = {"last_week_same_weekday": "主要比較：對上週同一天",
              "prev_day": "次要比較：對前一天"}
    for key, label in labels.items():
        c = d.get("comparisons", {}).get(key) or {}
        if "error" in c:
            out.append(f"{label}（{c.get('baseline_date', '')}）：{c['error']}")
            continue
        share = ""
        if c.get("supply_share_pct") is not None:
            share = (f"其中供給面 {c['supply_萬瓩']} 萬瓩"
                     f"（{c['supply_share_pct']}%）、"
                     f"需求面 {c['demand_萬瓩']} 萬瓩（{c['demand_share_pct']}%）")
        out.append(f"{label}（{c['baseline_date']}）：備轉容量率 "
                   f"{c['reserve_rate_pp']:+.2f} 個百分點，備轉容量 "
                   f"{c['reserve_萬瓩']:+.1f} 萬瓩，淨能力 "
                   f"{c['net_capacity_萬瓩']:+.1f} 萬瓩，尖峰負載 "
                   f"{c['peak_load_萬瓩']:+.1f} 萬瓩。{share}")
    # 週末交界提醒：當天週六（前一天週五）或當天週日（前一天週六）時，
    # 對前一天的比較會被週末排程誇大，以上週同一天為主。
    prev = d.get("comparisons", {}).get("prev_day") or {}
    if prev.get("baseline_date") and d.get("date"):
        wd, prev_wd = _weekday(d["date"]), _weekday(prev["baseline_date"])
        if (wd, prev_wd) in (("星期六", "星期五"), ("星期日", "星期六")):
            out.append(f"注意：前一天是{prev_wd}，週末排程使淨能力大幅下降，"
                       "對前一天的比較會誇大變化；以上週同一天為主。")
    return "\n".join(out)


def _fmt_rank(d: dict) -> str:
    """機組變動排名：掉最多與升最多的機組，只說哪裡變了。"""
    label = "上週同一天" if d.get("vs") == "last_week" else "前一天"
    out = [f"{d['date']} 機組出力變動（對{label} {d.get('baseline_date', '')}）："]
    for m in d.get("top_declines", []):
        out.append(f"  {m['unit']}：平均 {m['mean_mw']} MW，"
                   f"基準 {m['baseline_mean_mw']} MW，變化 {m['change_mw']:+.1f} MW，"
                   f"零出力 {m.get('zero_periods')} 時段，14:00 出力 {m.get('mw_1400')} MW。")
    ups = d.get("top_increases", [])
    if ups:
        out.append("出力上升最多：")
        for m in ups:
            out.append(f"  {m['unit']}：平均 {m['mean_mw']} MW，變化 {m['change_mw']:+.1f} MW。")
    for line in d.get("limits", []):
        out.append(f"限制：{line}")
    return "\n".join(out)


def _fmt_outage(d: dict) -> str:
    """停機排程：當天在計畫性停機的機組，列數與不同機組數分開講。"""
    out = [f"{d['date']} 計畫性停機 {d['row_count']} 列、{d['distinct_units']} 台不同機組："]
    for r in d.get("rows", []):
        note = f"（{r['note']}）" if r.get("note") else ""
        out.append(f"  {r['unit']}（{r.get('fuel', '')}）"
                   f"{r['start_date']}..{r['end_date']}{note}")
    for line in d.get("limits", []):
        out.append(f"限制：{line}")
    return "\n".join(out)


def _render(tool: str, result: str, question: str = "") -> str:
    """把一筆工具結果轉成可讀文字；解析失敗就原樣回傳。"""
    try:
        data = json.loads(result)
    except Exception:
        return result
    if isinstance(data, list):  # rag_search：每段先修整再貼
        parts = []
        for e in data:
            if not isinstance(e, dict):
                continue
            t = _trim_rag_hit(e.get("text", ""), question)
            if t.strip():
                parts.append(f"{t}（{e.get('source', '')}）")
        return "\n".join(parts)
    if not isinstance(data, dict):
        return ""
    if "note" in data and "尚未載入" in str(data["note"]):
        return ""
    if "error" in data:
        return str(data["error"])
    if "comparisons" in data:
        return _fmt_decompose(data)
    if "top_declines" in data:
        return _fmt_rank(data)
    if "rows" in data and "row_count" in data:
        return _fmt_outage(data)
    out = []
    records = data.get("records", [])
    for r in records:
        out.append(_fmt_record(r))
    trend = data.get("trend")
    if trend:
        n_green = sum(1 for r in records if r.get("lamp") == "綠燈")
        out.append(f"趨勢：最低 {trend['min_rate_pct']}%、最高 {trend['max_rate_pct']}%，"
                   f"{n_green}/{len(records)} 天綠燈。")
    for c in data.get("lamp_cases", []):
        out.append(f"燈號案例：備轉容量率 {c['reserve_rate_pct']}% → {c['lamp']}：{c['note']}")
    thresholds = data.get("thresholds")
    if isinstance(thresholds, dict):
        out.append("燈號門檻：" + "；".join(
            f"{_LAMP_ZH.get(k, k)}{v}" for k, v in thresholds.items()) + "。")
    return "\n".join(out)


# --- 歸因三段式 ---

def _parse_observations(observations: list) -> dict:
    """把工具紀錄拆成歸因四件套：數字拆解、機組排名、排程表、RAG 段落。"""
    parsed = {"decompose": None, "rank": None, "rank_error": None,
              "outage": None, "rag": [], "other": []}
    for tool, result in observations:
        try:
            data = json.loads(result)
        except Exception:
            continue
        if isinstance(data, list) and tool == "rag_search":
            parsed["rag"] = [e for e in data if isinstance(e, dict)]
            continue
        if not isinstance(data, dict):
            continue
        if "comparisons" in data:
            parsed["decompose"] = data
        elif "top_declines" in data:
            parsed["rank"] = data
        elif "error" in data and "每單位發電量" in str(data.get("error", "")):
            parsed["rank_error"] = str(data["error"])
        elif "rows" in data and "row_count" in data:
            parsed["outage"] = data
        elif "error" in data:
            parsed["other"].append(str(data["error"]))
    return parsed


def _hit_dates(text: str, question_year: int | None):
    """一段 RAG 文字裡提到的日期（date 物件清單）。"""
    dates = []
    for y, m, d in _DATE_TEXT_RE.findall(text):
        parsed = _parse_date(f"{y}-{int(m):02d}-{int(d):02d}")
        if parsed:
            dates.append(parsed)
    if question_year:
        for m, d in _MD_TEXT_RE.findall(text):
            parsed = _parse_date(f"{question_year}-{int(m):02d}-{int(d):02d}")
            if parsed:
                dates.append(parsed)
    return dates


def _cause_sentences(text: str) -> list:
    """一段事件文字裡講機組與原因的句子（最多 3 句），只留可引用的主張。"""
    kept = []
    for sent in re.split(r"[。\n；]", text):
        sent = sent.strip().lstrip("來源：")
        if not sent or len(sent) < 8:
            continue
        if any(u in sent for u in _UNIT_TOKENS) and (
                any(w in sent for w in _REASON_WORDS) or "萬瓩" in sent):
            kept.append(sent)
        if len(kept) >= 3:
            break
    return kept


def _named_mw(text: str):
    """一段原因文字裡具名原因的規模（萬瓩）：「共／合計／約 N 萬瓩」優先。"""
    m = _NAMED_MW_RE.search(text)
    if m:
        return float(m.group(1))
    return None


def _still_out_end(text: str, qdate):
    """段落寫明的停機結束日（「安檢至 10 月」這類明確寫法）。

    只有寫明結束日才算仍在停機：光寫「仍在安檢」「仍待換件」，沒有結束日，
    只能證明段落當天還沒歸隊，不能證明問題日期當天還在停機。
    沒有明確寫法回傳 None；只寫月份時，結束日算該月最後一天。
    """
    import calendar

    ends = []
    for y, m, d in _STILL_END_HYPHEN_RE.findall(text):
        parsed = _parse_date(f"{y}-{int(m):02d}-{int(d):02d}")
        if parsed:
            ends.append(parsed)
    for y, m, d in _STILL_END_RE.findall(text):
        month = int(m)
        if y:
            year = int(y)
        else:
            year = qdate.year if month >= qdate.month else qdate.year + 1
        day = int(d) if d else calendar.monthrange(year, month)[1]
        ends.append(_date(year, month, day))
    return max(ends) if ends else None


def _classify_rag_hit(text: str, qdate) -> str:
    """RAG 段落分類：cause（當日具名原因）／background（背景說明）／ignore。

    事件日期窗口：段落裡提到、且不晚於問題日期的最新日期，必須在問題日期
    前 3 天內，才算同日原因；超過 3 天時，只有段落寫明停機結束日且涵蓋問題
    日期、段落日期又在 7 天內，才算仍在停機的原因。沒有日期的段落不能證明
    是當日原因，不算。背景說明（語料自己標明不是當日出處）不算當日原因；
    燈號定義、303 案例這類沒有機組＋原因主張的段落直接忽略。
    """
    if any(m in text for m in _BACKGROUND_MARKERS):
        return "background"
    if qdate is not None:
        dates = _hit_dates(text, qdate.year)
        if dates:
            if any(d > qdate for d in dates):
                return "ignore"
            latest = max(dates)
            gap = (qdate - latest).days
            if gap > _CAUSE_WINDOW_DAYS:
                end = _still_out_end(text, qdate)
                if end is None or end < qdate or gap > _ONGOING_WINDOW_DAYS:
                    return "ignore"
        else:
            # 沒有日期的段落：無法證明是問題日期當日的原因。
            return "ignore"
    if any(u in text for u in _UNIT_TOKENS) and \
            any(w in text for w in _REASON_WORDS):
        return "cause"
    return "ignore"


def _schedule_remainder_line(outage: dict, net: float, named_mw: float | None) -> str:
    """排程表原因的餘額說明：機組已具名，但排程表不帶停機容量。

    餘額是對上週同一天淨能力變化減去 RAG 具名百萬瓩數字後剩下、沒有每台機組
    數字可以對上的部分；有排程表原因時不寫「沒有具名原因可以解釋」。
    """
    rows = outage.get("rows", []) or []
    shown = "、".join(
        f"{r['unit']}（{r['start_date']}..{r['end_date']}）" for r in rows[:3])
    total = outage.get("distinct_units") or len(rows)
    remainder = round(net + (named_mw or 0.0), 1)
    return (
        f"計畫性停機已列為具名原因（{shown}等 {total} 台，詳見「可能原因」），"
        "但排程表不帶每台機組的停機容量，無法算出它們合共佔缺口的多少；"
        f"餘額約 {remainder:+.1f} 萬瓩（對上週同一天淨能力 {net:+.1f} 萬瓩的變化，"
        "減去 RAG 具名百萬瓩數字後剩下、沒有每台機組數字可以對上的部分）。"
    )


def _compose_attribution(question: str, observations: list) -> str:
    """歸因三段式：數據顯示／可能原因與出處／查不到的部分。"""
    qdate_str = _question_date(question)
    qdate = _parse_date(qdate_str) if qdate_str else None
    p = _parse_observations(observations)
    dec = p["decompose"]

    # -- 第一段：數據顯示（數字 only；上週同一天為主要比較）--
    s1 = []
    if dec:
        s1.append(_fmt_decompose(dec))
    else:
        s1.append(f"{qdate_str or '指定日期'}沒有每日供需資料，無法拆解，不編造數字。")
    if p["rank"]:
        s1.append(_fmt_rank(p["rank"]))
        s1.append("機組排名只說哪裡變了，不說為什麼變：出力掉了不等於機組故障。")
    else:
        s1.append("每單位數據僅涵蓋最近 3 個月，本日無資料。")

    # -- 第二段：可能原因與出處（只收有來源的原因）--
    s2 = []
    named_mw = None
    _seen_causes: list = []  # 已收的原因（規模，機組集合），重複的事件群只留一段
    rag_causes, rag_background = [], []
    for hit in p["rag"]:
        kind = _classify_rag_hit(hit.get("text", ""), qdate)
        if kind == "cause":
            rag_causes.append(hit)
        elif kind == "background":
            rag_background.append(hit)
    for hit in rag_causes:
        sents = _cause_sentences(hit.get("text", ""))
        body = "；".join(sents) if sents else _trim_rag_hit(hit.get("text", ""), question)
        mw = _named_mw(hit.get("text", ""))
        if mw is None:
            # 後備：原因句裡的萬瓩數字（例如「共少 290 萬瓩」）。
            m_any = _ANY_MW_RE.search(body)
            mw = float(m_any.group(1)) if m_any else None
        units = frozenset(u for u in _UNIT_TOKENS if u in body)
        # 同一事件群在多段重複出現：規模相同、機組相同時只留第一段，不重複貼。
        if mw is not None and any(mw == m and units and units <= seen
                                  for m, seen in _seen_causes):
            continue
        _seen_causes.append((mw, units))
        s2.append(f"{body}（來源：{hit.get('source', '')}）")
        if mw is not None:
            # 同一事件群在多段重複出現時取最大，不重複相加。
            named_mw = mw if named_mw is None else max(named_mw, mw)
    outage = p["outage"]
    if outage and not outage.get("error"):
        rows, distinct = outage.get("rows", []), outage.get("distinct_units", 0)
        if distinct >= 2:
            units = ", ".join(outage.get("units", []))
            detail = "、".join(
                f"{r['unit']}（{r['start_date']}..{r['end_date']}）" for r in rows[:6])
            extra = f"等共 {outage['row_count']} 列" if len(rows) > 6 else ""
            s2.append(f"計畫性停機：{units}等 {distinct} 台機組正在大修／歲修，"
                      f"{detail}{extra}（來源：台電公開資料 d006008 停機排程表）。")
    if dec:
        last = (dec.get("comparisons") or {}).get("last_week_same_weekday") or {}
        load = last.get("peak_load_萬瓩")
        # 需求升幅夠大（200 萬瓩以上）才列為原因；小幅波動是日常起伏，不列。
        if isinstance(load, (int, float)) and load >= 200:
            s2.append(f"需求上升：尖峰負載比上週同一天 +{load:.1f} 萬瓩"
                      "（來源：每日供需資料）。")
    has_schedule_cause = bool(
        outage and not outage.get("error")
        and (outage.get("distinct_units") or 0) >= 2)
    has_event_cause = bool(rag_causes) or has_schedule_cause

    # -- 第三段：查不到的部分（未解釋餘額一律寫出大小）--
    s3 = []
    last = (dec.get("comparisons") or {}).get("last_week_same_weekday") or {} if dec else {}
    net = last.get("net_capacity_萬瓩")
    if dec and isinstance(net, (int, float)):
        if named_mw is not None:
            remainder = round(net + named_mw, 1)
            if abs(remainder) >= 10:
                s3.append(f"具名原因約 {named_mw:g} 萬瓩，僅佔對上週同一天淨能力"
                          f" {net:+.1f} 萬瓩缺口的一部分，餘額約 {remainder:+.1f} 萬瓩"
                          "來自週末排程與未指認機組變動，或資料覆蓋不到的部分。")
            else:
                s3.append(f"具名原因約 {named_mw:g} 萬瓩，已大致覆蓋對上週同一天"
                          f"淨能力 {net:+.1f} 萬瓩的缺口，無明顯未解釋餘額。")
            if has_schedule_cause:
                # 排程表原因也有，但不帶停機容量，未計入上述具名數字。
                s3.append(_schedule_remainder_line(outage, net, named_mw))
        elif has_schedule_cause and net < 0:
            s3.append(_schedule_remainder_line(outage, net, None))
        elif net < 0:
            s3.append(f"當日缺口（對上週同一天淨能力 {net:+.1f} 萬瓩）"
                      "沒有具名原因可以解釋。")
    if dec and qdate_str:
        wd = _weekday(qdate_str)
        last_pp = last.get("reserve_rate_pp")
        if wd in ("星期六", "星期日") and not has_event_cause \
                and isinstance(last_pp, (int, float)) \
                and abs(last_pp) < 5:
            s3.append(f"本日為{wd}，與上週同一天相比備轉容量率只差 {last_pp:+.2f} 個百分點，"
                      f"低備轉屬週末例行排程型態（淨能力約 {dec['net_capacity_萬瓩']} 萬瓩，"
                      "遠低於平日），無事件需要解釋。")
    if p["rank_error"] or not p["rank"]:
        s3.append("每單位數據僅涵蓋最近 3 個月，本日無資料；每單位變動無法排名。")
    s3.append("民營機組（和平、嘉惠等）在每單位數據中看不見，出事也查不到。")
    if not rag_causes and not (outage and (outage.get("distinct_units") or 0) >= 2):
        s3.append("沒有當日可引用的事件來源（新聞／公告／排程表皆無當日命中）。")
    if outage and not outage.get("error") and outage.get("row_count") == 1:
        r = outage["rows"][0]
        s3.append(f"排程表僅命中 {r['unit']} 一筆（{r['start_date']}..{r['end_date']}，"
                  f"{r.get('note', '')}），與當日缺口規模不相稱，不列為具名原因。")
    if outage and not outage.get("error") and outage.get("row_count") == 0:
        s3.append("排程表當日無計畫性停機命中。")
    for hit in rag_background[:1]:
        first = _trim_rag_hit(hit.get("text", ""), question).split("。")[0].strip()
        if first:
            s3.append(f"背景說明（非當日出處）：{first}。（來源：{hit.get('source', '')}）")
    if not s3:
        s3.append("本日原因皆有出處，無未解釋餘額。")
    if not s2:
        s2.append("無具名原因 — 僅有數字拆解。")

    lines = ["## 數據顯示", *s1, "", "## 可能原因與出處", *s2, "",
             "## 查不到的部分", *s3, "",
             "【來源：台電公開資料（mcp_server/data/power_daily.json、"
             "unit_daily.json、outage_schedule.json）；"
             "經濟部新聞與 303 停電事故檢討報告】",
             "提醒：本回答不保證是否停電，也不構成投資建議。"]
    return "\n".join(lines)


def compose_power_answer(question: str, observations: list) -> str:
    """供電查詢的答案：歸因問題用三段式，其餘問題轉述查到的台電資料；沒資料就說還沒載入，不編數字。"""
    if is_attribution_question(question):
        return _compose_attribution(question, observations)
    lines = []
    loaded = False
    for tool, result in observations:
        text = _render(tool, result, question)
        if text.strip():
            lines.append(text)
            loaded = True
    if not loaded:
        lines.append(_data_note())
    if any(kw in question for kw in ("排程", "避開", "夜尖峰", "工廠", "產線")):
        if loaded:
            lines.append(
                "排程建議：夜尖峰（太陽下山後，太陽光電歸零）是一天備轉最緊的時段，"
                "彈性用電盡量避開夜尖峰；這只是一般原則，不是調度指令，也無法保證是否停電。"
            )
        else:
            lines.append(
                "排程建議要等實際數字填入後才能給；一般原則是彈性用電避開夜尖峰，"
                "但這只是一般原則，不是調度指令，也無法保證是否停電。"
            )
    lines.append("【來源：台電公開資料（mcp_server/data/power_daily.json、"
               "unit_daily.json、outage_schedule.json）；"
               "經濟部新聞與 303 停電事故檢討報告】")
    lines.append("提醒：本回答不保證是否停電，也不構成投資建議。")
    return "\n".join(lines)
