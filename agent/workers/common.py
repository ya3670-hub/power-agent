"""Worker 共用：讀取 Skill 檔（frontmatter 的 name、description 加編號步驟）。

Skill 放在 agent/skills/，載不到或格式不對就拋錯，Worker 不開工。
"""
from __future__ import annotations

import re
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
_STEP_RE = re.compile(r"^\d+[.、]\s*(.+)$", re.M)


def load_skill(name: str) -> dict:
    """讀一個 Skill，回傳 {"name", "description", "steps", "text"}。"""
    path = SKILLS_DIR / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError(f"Skill 缺 frontmatter：{path}")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:  # 只切第一個冒號，description 裡的冒號要留著
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    if not meta.get("name"):
        raise ValueError(f"Skill frontmatter 缺 name：{path}")
    steps = [s.strip() for s in _STEP_RE.findall(text)]
    if not steps:
        raise ValueError(f"Skill 沒有編號步驟：{path}")
    return {"name": meta["name"], "description": meta.get("description", ""),
            "steps": steps, "text": text}
