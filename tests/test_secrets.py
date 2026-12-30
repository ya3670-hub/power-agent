"""agent/secrets.py 的測試：檔案內容讀進環境變數，條件與白名單。"""
import os

import pytest

from agent.secrets import load_secrets


@pytest.fixture(autouse=True)
def _restore_environ():
    """load_secrets() 直接寫 os.environ：每題結束還原，機密不留在測試行程裡。

    只用 monkeypatch 不夠：monkeypatch.delenv 在變數本來就不存在時不記錄，
    之後 load_secrets() 寫進去的值在 teardown 時不會被清掉。
    """
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


def test_file_content_used_when_var_unset(tmp_path, monkeypatch):
    f = tmp_path / "key"
    f.write_text("s3cret\n", encoding="utf-8")
    monkeypatch.setenv("LLM_API_KEY_FILE", str(f))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert "LLM_API_KEY" in load_secrets()
    assert os.environ["LLM_API_KEY"] == "s3cret"


def test_existing_var_not_overwritten(tmp_path, monkeypatch):
    f = tmp_path / "key"
    f.write_text("from-file", encoding="utf-8")
    monkeypatch.setenv("LLM_API_KEY_FILE", str(f))
    monkeypatch.setenv("LLM_API_KEY", "from-env")
    assert "LLM_API_KEY" not in load_secrets()
    assert os.environ["LLM_API_KEY"] == "from-env"


def test_missing_file_skipped_without_error(tmp_path, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN_FILE", str(tmp_path / "missing"))  # 檔案不存在就略過
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    assert load_secrets() == []
    assert "MCP_TOKEN" not in os.environ


def test_unlisted_names_ignored(tmp_path, monkeypatch):
    f = tmp_path / "other"
    f.write_text("should-not-load", encoding="utf-8")
    monkeypatch.setenv("SOMETHING_ELSE_FILE", str(f))
    monkeypatch.delenv("SOMETHING_ELSE", raising=False)
    assert load_secrets() == []
    assert "SOMETHING_ELSE" not in os.environ


def test_no_secret_leaks_into_process_env():
    """前面的測試都跑過 load_secrets()，行程環境裡不能留下 LLM_API_KEY。"""
    assert "LLM_API_KEY" not in os.environ
    assert "MCP_TOKEN" not in os.environ
