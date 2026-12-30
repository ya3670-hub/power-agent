"""狀態存檔／讀取（S1）：原子寫入——先寫暫存檔再改名，中斷也不會留一半的檔案。

每一步都存檔，續跑就是讀取最後一次存好的狀態繼續做。
"""
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field


@dataclass
class State:
    question: str = ""
    steps: int = 0
    messages: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    status: str = "running"  # running（進行中）| done（完成）| max_steps（到步數上限）| needs_human（需要人工確認）

    def save(self, path: str) -> str:
        """把狀態用原子寫入存成 JSON 檔案，回傳路徑。"""
        directory = os.path.dirname(os.path.abspath(path)) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".state-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return path

    @classmethod
    def load(cls, path: str) -> "State":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return cls(
            question=data.get("question", ""),
            steps=data.get("steps", 0),
            messages=data.get("messages", []),
            trace=data.get("trace", []),
            status=data.get("status", "running"),
        )


def save_state(state: State, path: str) -> str:
    return state.save(path)


def load_state(path: str) -> State:
    return State.load(path)
