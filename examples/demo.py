"""端到端 demo：跑通「DeepSeek + 爬虫工具」的完整 agent 循环。

使用前：
1. 复制 .env.example 为 .env，填入你的 DEEPSEEK_API_KEY
2. pip install -r requirements.txt
3. python examples/demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# 让 examples 能 import 到 harness 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness import Agent, ToolRegistry, load_config
from harness.core.tools import ALL_TOOLS


def main() -> None:
    config = load_config()
    if not config.api_key:
        print("未找到 DEEPSEEK_API_KEY，请先在 .env 中配置。")
        return

    registry = ToolRegistry()
    for t in ALL_TOOLS:
        registry.register(t)

    def log_event(ev: dict) -> None:
        if ev["type"] == "tool.call":
            p = ev["payload"]
            preview = str(p["result"])[:120].replace("\n", " ")
            print(f"  [工具] {p['name']}({p['args']}) -> {preview}...")
        elif ev["type"] == "final":
            print(f"  [答案] {ev['payload']['content']}")

    agent = Agent(config=config, registry=registry, on_event=log_event)

    task = "请抓取 https://example.com 这个网页，然后用一句话概括这个网站是做什么的。"
    print(f"任务：{task}\n")
    answer, session = agent.run(task)
    print(f"\n最终结果：\n{answer}")
    print(f"\n(session={session.id}, 共 {len(session.messages)} 条消息, "
          f"{len(session.tool_history())} 次工具调用, {len(session.events)} 个事件)")


if __name__ == "__main__":
    main()
