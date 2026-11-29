"""core —— deepseek-harness 核心。

模块划分对齐 Codex 风格 harness：
- agent.py        Agent 门面（组装 + run）
- agent_loop.py   主循环（一轮轮推进直到最终答案）
- llm.py          LLM 客户端
- session/        会话管理（历史、fork、repair、tool_history、持久化）
- system_prompt.py 系统提示词
- tools/          工具定义、注册表、内置爬虫工具
- types.py        消息/事件类型
"""
from .agent import Agent
from .agent_loop import run_loop
from .llm import LLMClient
from .session import Session
from .tools import Tool, ToolRegistry, tool
from .types import Message, TurnResult

__all__ = [
    "Agent",
    "LLMClient",
    "Message",
    "Session",
    "Tool",
    "ToolRegistry",
    "TurnResult",
    "run_loop",
    "tool",
]
