"""core 类型定义：消息、事件等基础数据结构。

对齐老师示例中的 types.ts / know-event-types.ts 的角色，
用最简 Python dataclass 表达。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

# 消息角色
Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class Message:
    role: Role
    content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None
    name: str | None = None

    def to_openai(self) -> dict[str, Any]:
        """转成 OpenAI 兼容的消息格式。"""
        msg: dict[str, Any] = {"role": self.role}
        if self.content is not None:
            msg["content"] = self.content
        if self.tool_calls:
            msg["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            msg["tool_call_id"] = self.tool_call_id
        if self.name:
            msg["name"] = self.name
        return msg


@dataclass
class TurnResult:
    """agent-loop 单轮的执行结果。"""

    status: Literal["continue", "final", "max_iterations"]
    content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


# 事件类型（对齐 know-event-types.ts 的角色：记录 agent 运行过程中发生的事）
AgentEvent = dict[str, Any]
