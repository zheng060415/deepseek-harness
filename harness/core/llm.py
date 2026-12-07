"""core/llm.py —— LLM 客户端。

对齐老师示例中 llm/ 目录的角色：core 中所有模型交互的统一出口。
"""
from __future__ import annotations

from typing import Any

from openai import OpenAI

from ..config import Config


class LLMClient:
    """DeepSeek 客户端（OpenAI 兼容接口）。"""

    def __init__(self, config: Config) -> None:
        self._client = OpenAI(api_key=config.api_key, base_url=config.base_url)
        self.model = config.model
        self.temperature = config.temperature

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> Any:
        """发送一次对话请求，返回完整 completion。tools 非空时模型可发起 tool_calls。"""
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "timeout": 60.0,
        }
        if tools:
            kwargs["tools"] = tools
        return self._client.chat.completions.create(**kwargs)
