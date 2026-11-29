"""core/session/ —— 会话管理。

对齐老师示例中 session/ 的角色（index.ts / fork / repair / tool-history / surface 的最简等价）：
- Session：一次对话的完整状态（消息历史 + 事件记录）
- fork：从现有会话派生新会话（保留历史、独立演进）
- tool_history：工具调用历史的查询
- repair：消息序列自愈（比如 tool_call 后缺 tool 结果时补占位，避免请求被 API 拒绝）
"""
from __future__ import annotations

import copy
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from ..types import AgentEvent, Message


@dataclass
class Session:
    """一次 agent 会话：消息历史 + 事件流 + 元信息。"""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    messages: list[Message] = field(default_factory=list)
    events: list[AgentEvent] = field(default_factory=list)
    parent_id: str | None = None

    # ---- 消息管理 ----

    def add(self, msg: Message) -> None:
        self.messages.append(msg)

    def openai_messages(self) -> list[dict[str, Any]]:
        return [m.to_openai() for m in self.messages]

    # ---- tool history ----

    def tool_history(self) -> list[dict[str, Any]]:
        """所有工具调用记录：name / arguments / result。"""
        history: list[dict[str, Any]] = []
        pending: dict[str, dict[str, Any]] = {}
        for m in self.messages:
            if m.role == "assistant" and m.tool_calls:
                for tc in m.tool_calls:
                    entry = {
                        "name": tc["function"]["name"],
                        "arguments": tc["function"]["arguments"],
                        "result": None,
                    }
                    pending[tc["id"]] = entry
                    history.append(entry)
            elif m.role == "tool" and m.tool_call_id in pending:
                pending[m.tool_call_id]["result"] = m.content
        return history

    # ---- repair ----

    def repair(self) -> int:
        """自愈消息序列：为没有对应 tool 结果的 tool_call 补占位结果。

        返回修复的条数。放在发送给 LLM 之前调用。
        """
        fixed = 0
        answered: set[str] = {
            m.tool_call_id for m in self.messages if m.role == "tool" and m.tool_call_id
        }
        for i, m in enumerate(self.messages):
            if m.role == "assistant" and m.tool_calls:
                missing = [tc for tc in m.tool_calls if tc["id"] not in answered]
                if not missing:
                    continue
                insert_at = i + 1
                for j, tc in enumerate(missing):
                    self.messages.insert(
                        insert_at + j,
                        Message(
                            role="tool",
                            tool_call_id=tc["id"],
                            content="（会话修复：该工具调用无结果记录）",
                        ),
                    )
                    fixed += 1
        return fixed

    # ---- fork ----

    def fork(self) -> Session:
        """派生新会话：深拷贝历史，独立演进，记录父会话 id。"""
        child = Session(
            messages=copy.deepcopy(self.messages),
            events=copy.deepcopy(self.events),
            parent_id=self.id,
        )
        self.emit("session.fork", {"child_id": child.id})
        return child

    # ---- events ----

    def emit(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append({"type": event_type, "payload": payload or {}})

    def dump(self, path: str) -> None:
        """会话持久化到 JSON。"""
        data = {
            "id": self.id,
            "parent_id": self.parent_id,
            "messages": [m.to_openai() for m in self.messages],
            "events": self.events,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> Session:
        """从 JSON 恢复会话。"""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        sess = cls(id=data["id"], parent_id=data.get("parent_id"))
        sess.messages = [Message(**m) for m in data["messages"]]
        sess.events = data.get("events", [])
        return sess
