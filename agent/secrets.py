"""從檔案讀取機密：設定 X_FILE=/run/secrets/x，程式啟動時把檔案內容放進 X。
機密不放環境變數，就不會出現在 docker inspect、日誌或錯誤訊息裡。"""
import os
from pathlib import Path

# 只處理明確列出的名稱：不能把任意 *_FILE（例如 SSL_CERT_FILE）整個讀進環境變數
NAMES = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "MCP_TOKEN")


def load_secrets() -> list[str]:
    loaded = []
    for name in NAMES:
        path = os.environ.get(f"{name}_FILE")
        if path and Path(path).is_file() and not os.environ.get(name):  # 已經有值就不覆蓋
            os.environ[name] = Path(path).read_text(encoding="utf-8").strip()
            loaded.append(name)
    return loaded
