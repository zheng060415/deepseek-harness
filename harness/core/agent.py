"""core/agent.py —— Agent 门面：把 session / llm / tools / agent-loop 组装起来。

agent 的角色：对外暴露最简接口 Agent.run(task)。
"""

from __future__ import annotations

from collections.abc import Callable

from ..config import Config
from .agent_loop import run_loop
from .llm import LLMClient
from .session import Session
from .system_prompt import SYSTEM_PROMPT
from .tools import ToolRegistry
from .types import Message


class Agent:
    def __init__(
        self,
        config: Config,
        registry: ToolRegistry | None = None,
        client: LLMClient | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        on_event: Callable[[dict], None] | None = None,
    ) -> None:
        self.config = config
        self.registry = registry or ToolRegistry()
        self.client = client or LLMClient(config)
        self.system_prompt = system_prompt
        self.on_event = on_event

    def new_session(self) -> Session:
        """创建一个带 system 消息的新会话。"""
        sess = Session()
        sess.add(Message(role="system", content=self.system_prompt))
        return sess

    def run(self, task: str, session: Session | None = None) -> tuple[str, Session]:
        """执行任务。可传入已有 session 继续对话；返回 (最终答案, 会话)。"""
        sess = session or self.new_session()
        sess.add(Message(role="user", content=task))
        answer = run_loop(
            sess,
            self.client,
            self.registry,
            max_iterations=self.config.max_iterations,
            on_event=self.on_event,
        )
        return answer, sess
