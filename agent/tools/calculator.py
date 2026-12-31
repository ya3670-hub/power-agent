"""本地計算工具（S1 第二個工具）：YoY / QoQ、百分點變化。"""
def yoy(current: float, prior: float) -> float:
    return round((current - prior) / prior * 100, 1)

def qoq(current: float, prior: float) -> float:
    return round((current - prior) / prior * 100, 1)

def margin_change_pp(current: float, prior: float) -> float:
    return round(current - prior, 1)
