"""测试 agent 主循环：用 mock client 验证「思考 → 调工具 → 观察 → 答案」闭环。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness import Agent, load_config
from harness.core.agent_loop import run_loop
from harness.core.session import Session
from harness.core.tools import ToolRegistry, tool
from harness.core.types import Message


# ---- mock client：第 N 次调用返回 tool_call，之后返回最终答案 ----
class _Msg:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


class _TC:
    def __init__(self, name, arguments):
        self.id = "call_1"
        self.function = type("F", (), {"name": name, "arguments": arguments})()


class _Choice:
    def __init__(self, content=None, tool_calls=None):
        self.message = _Msg(content, tool_calls)


class _Resp:
    def __init__(self, content=None, tool_calls=None):
        self.choices = [_Choice(content, tool_calls)]


class MockClient:
    """每次调用返回 tool_call（除非 always_tool_call=False，第二次起返回 content）。"""

    def __init__(self, content="最终答案", tool_name="echo", tool_args='{"x": "hi"}', always_tool_call=False):
        self.content = content
        self.tool_name = tool_name
        self.tool_args = tool_args
        self.always_tool_call = always_tool_call
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        if self.always_tool_call or self.calls == 1:
            return _Resp(tool_calls=[_TC(self.tool_name, self.tool_args)])
        return _Resp(content=self.content)


def _make_registry():
    reg = ToolRegistry()
    reg.register(tool("echo", "回显输入", {
        "type": "object",
        "properties": {"x": {"type": "string"}},
        "required": ["x"],
    })(lambda x: f"echo:{x}"))
    return reg


def _make_session(system="sys"):
    sess = Session()
    sess.add(Message(role="system", content=system))
    return sess


def test_simple_tool_then_answer():
    client = MockClient(tool_name="echo", tool_args='{"x": "hi"}')
    sess = _make_session()
    events = []
    answer = run_loop(sess, client, _make_registry(), on_event=lambda e: events.append(e))
    assert answer == "最终答案"
    # 事件流：一次 tool.call，一次 final
    types = [e["type"] for e in events]
    assert types == ["tool.call", "final"]
    # tool 结果回填正确（通过 tool_history 查）
    hist = sess.tool_history()
    assert hist[0]["name"] == "echo"
    assert hist[0]["result"] == "echo:hi"


def test_unknown_tool_returns_readable_error():
    client = MockClient(tool_name="no_such_tool", tool_args="{}")
    sess = _make_session()
    answer = run_loop(sess, client, _make_registry())
    assert answer == "最终答案"  # 循环仍能收敛
    # 未知工具的错误已被转成可读文本回填
    assert "未知工具" in sess.tool_history()[0]["result"]


def test_invalid_json_args_not_crash():
    client = MockClient(tool_name="echo", tool_args="not-json")
    sess = _make_session()
    answer = run_loop(sess, client, _make_registry())
    assert answer == "最终答案"
    assert "参数不是合法 JSON" in sess.tool_history()[0]["result"]


def test_agent_run_returns_answer_and_session():
    cfg = load_config()
    cfg.api_key = "dummy"
    agent = Agent(config=cfg, registry=_make_registry(),
                  client=MockClient(content="完成任务"), system_prompt="sys")
    answer, sess = agent.run("请测试")
    assert answer == "完成任务"
    # session 里有 system + user 消息
    assert sess.messages[0].role == "system"
    assert sess.messages[1].role == "user"
    assert sess.messages[1].content == "请测试"


def test_max_iterations_guard():
    # 每次都返回 tool_call，永不收敛 → 应触发 max_iterations
    client = MockClient(always_tool_call=True)
    sess = _make_session()
    answer = run_loop(sess, client, _make_registry(), max_iterations=3)
    # 轮数用尽后不再工具调用、强制模型总结（mock 仍返回 tool_call 无文本 → 走占位文案）
    assert "达到最大迭代次数" in answer
    # 事件流：先 max_iterations，随后强制总结产生 final（不再有工具调用）
    assert sess.events[-1]["type"] == "final"
    assert any(ev["type"] == "max_iterations" for ev in sess.events)
