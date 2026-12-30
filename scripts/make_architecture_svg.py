#!/usr/bin/env python3
"""產生 README 用的架構圖 docs/architecture.svg。

畫法：方框＋箭頭，文字用 text-anchor=middle 置中定位，不靠字元格對齊，
所以在任何渲染器上都不會跑掉。字寬用寬鬆估算檢查（中文 1.0em、英文 0.55em），
確保文字不超出方框。
"""

import xml.etree.ElementTree as ET

W, H = 920, 600
TITLE = 21
BODY = 17
SMALL = 15

BG = "#ffffff"
INK = "#1f2937"
MUTED = "#4b5563"
BOX = "#ffffff"
ACCENT = "#2563eb"
LAYER = "#eff6ff"
ARROW = "#374151"

lines = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text_width(s, size):
    w = 0.0
    for ch in s:
        w += 1.0 if ord(ch) > 0x2E7F else 0.55
    return w * size


def check(text, x, size, max_w):
    w = text_width(text, size)
    assert w <= max_w, f"文字太寬 {w:.0f} > {max_w}: {text}"


def box(x, y, w, h, fill=BOX, stroke=INK, sw=2):
    lines.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
    )


def text(x, y, s, size=TITLE, color=INK, bold=False, anchor="middle"):
    check(s, x, size, 880)
    b = ' font-weight="bold"' if bold else ""
    lines.append(
        f'<text x="{x}" y="{y}" font-family="sans-serif" font-size="{size}" '
        f'fill="{color}" text-anchor="{anchor}"{b}>{esc(s)}</text>'
    )


def arrow(x, y1, y2):
    lines.append(
        f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="{ARROW}" stroke-width="2"/>'
    )
    lines.append(
        f'<polygon points="{x},{y2} {x - 6},{y2 - 10} {x + 6},{y2 - 10}" fill="{ARROW}"/>'
    )


def wide_box(y, h, main, sub=None):
    box(120, y, 680, h)
    cy = 460
    if sub is None:
        text(cy, y + h / 2 + 7, main, TITLE, bold=True)
    else:
        text(cy, y + 26, main, TITLE, bold=True)
        text(cy, y + 52, sub, BODY, color=MUTED)


def layer_box(x, title, rows):
    box(x, 396, 280, 158, fill=LAYER, stroke=ACCENT)
    text(x + 140, 428, title, TITLE, color=ACCENT, bold=True)
    lines.append(
        f'<line x1="{x + 20}" y1="442" x2="{x + 260}" y2="442" '
        f'stroke="{ACCENT}" stroke-width="1.5"/>'
    )
    y = 470
    for r in rows:
        check(r, x + 140, SMALL, 250)
        text(x + 140, y, r, SMALL)
        y += 26


# 問問題
wide_box(16, 48, "使用者提問：某天備轉為什麼這麼低")
arrow(460, 64, 92)
# 編排器
wide_box(92, 62, "Orchestrator（agent/orchestrator.py）", "data → analysis → report")
arrow(460, 154, 182)
# 迴圈
wide_box(182, 62, "共用迴圈 Harness（agent/loop.py）", "路由：LLM，沒金鑰走確定性規則；步數上限 8")
arrow(460, 244, 272)
# 工具
wide_box(272, 62, "歸因工具（自建 MCP power-mcp＋本地 rag_search）",
         "decompose_change、rank_unit_changes、get_outage_schedule、rag_search")
# 三個箭頭
for cx in (150, 460, 770):
    arrow(cx, 334, 396)
# 三層
layer_box(10, "數字層", ["當天數字＋兩個基準日", "每日供需 699 天", "JSON / MongoDB"])
layer_box(320, "機組層", ["出力變動最大的機組排名", "每單位發電量", "37331 存檔"])
layer_box(630, "事件層", ["排程表命中＋精選大事記出處", "停機排程 35393＋Qdrant RAG", "精選大事記 10 篇"])
# 備註
text(460, 584, "人工確認：危險工具（匯出摘要）須人工確認；執行軌跡與日誌寫進 MongoDB。",
     SMALL, color=MUTED)

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
    f'viewBox="0 0 {W} {H}" role="img" aria-label="台電供電變化歸因助手架構圖">\n'
    f'<rect width="{W}" height="{H}" fill="{BG}"/>\n'
    + "\n".join(lines)
    + "\n</svg>\n"
)

ET.fromstring(svg)  # XML 格式檢查
with open("docs/architecture.svg", "w", encoding="utf-8") as f:
    f.write(svg)
print(f"docs/architecture.svg 已產生，{len(svg)} bytes")
