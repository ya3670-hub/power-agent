"""人工確認（S1）：危險工具 export/send 前攔截。"""
def require_confirm(tool_name: str) -> bool:
    return input(f"確認執行危險工具 {tool_name}？(y/n): ").strip().lower() == "y"
