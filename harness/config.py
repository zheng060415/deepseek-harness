"""配置加载：从环境变量 / .env 文件读取 DeepSeek 相关配置。"""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass
class Config:
    api_key: str
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-chat"
    max_iterations: int = 10
    temperature: float = 0.0


def load_config(dotenv_path: str | None = None) -> Config:
    """加载 .env（若存在）再读环境变量，环境变量优先级更高。"""
    load_dotenv(dotenv_path=dotenv_path)
    return Config(
        api_key=os.getenv("DEEPSEEK_API_KEY", ""),
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        max_iterations=int(os.getenv("HARNESS_MAX_ITERATIONS", "10")),
        temperature=float(os.getenv("HARNESS_TEMPERATURE", "0.0")),
    )
