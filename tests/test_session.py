"""测试会话管理：fork / repair / tool_history / 持久化。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.core.session import Session
from harness.core.types import Message


def test_fork_preserves_history_and_records_parent():
    s = Session()
    s.add(Message(role="user", content="hi"))
    child = s.fork()
    assert child.id != s.id
    assert child.parent_id == s.id
    assert child.messages[0].content == "hi"


def test_repair_fills_missing_tool_result():
    s = Session()
    s.add(Message(
        role="assistant",
        content=None,
        tool_calls=[{"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}],
    ))
    fixed = s.repair()
    assert fixed == 1
    # 补了一条 tool 消息
    assert s.messages[-1].role == "tool"
    assert s.messages[-1].tool_call_id == "c1"


def test_repair_is_idempotent():
    s = Session()
    s.add(Message(role="assistant", tool_calls=[{"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}]))
    assert s.repair() == 1
    assert s.repair() == 0  # 第二次无需再修


def test_tool_history_records_result():
    s = Session()
    s.add(Message(role="assistant", tool_calls=[{"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}]))
    s.add(Message(role="tool", tool_call_id="c1", content="result-123"))
    hist = s.tool_history()
    assert hist[0]["name"] == "x"
    assert hist[0]["result"] == "result-123"


def test_dump_and_load(tmp_path):
    s = Session()
    s.add(Message(role="user", content="hello"))
    s.add(Message(role="assistant", tool_calls=[{"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}]))
    p = tmp_path / "s.json"
    s.dump(str(p))
    s2 = Session.load(str(p))
    assert s2.id == s.id
    assert len(s2.messages) == 2
    assert s2.messages[0].content == "hello"
