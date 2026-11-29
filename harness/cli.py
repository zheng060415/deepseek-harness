"""CLI 入口：在终端直接运行 agent。

用法：
    harness "帮我搜索 xxx 并总结"
    harness --verbose "抓取 https://example.com 并概括"
    harness --max-iters 5 "任务描述"
"""
from __future__ import annotations

import argparse
import sys

from .config import load_config
from .core import Agent
from .core.tools import ALL_TOOLS, ToolRegistry


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="harness",
        description="deepseek-harness：一个最小的大模型 agent，可搜索 / 抓取网页完成任务。",
    )
    p.add_argument("task", help="要交给 agent 完成的任务（自然语言）")
    p.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="打印 agent 的每一步工具调用与中间结果",
    )
    p.add_argument(
        "--max-iters",
        type=int,
        default=None,
        help="最大迭代轮数（默认取配置值）",
    )
    p.add_argument(
        "--no-tools",
        action="store_true",
        help="不加载任何工具，仅做纯对话",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    config = load_config()
    if not config.api_key:
        print("错误：未找到 DEEPSEEK_API_KEY，请在项目根目录的 .env 中配置，或设置环境变量。", file=sys.stderr)
        return 1
    if args.max_iters is not None:
        config.max_iterations = args.max_iters

    registry = ToolRegistry()
    if not args.no_tools:
        for t in ALL_TOOLS:
            registry.register(t)

    def log_event(ev: dict) -> None:
        if not args.verbose:
            return
        if ev["type"] == "tool.call":
            p = ev["payload"]
            preview = str(p["result"])[:120].replace("\n", " ")
            print(f"  [工具] {p['name']}({p['args']}) -> {preview}...")
        elif ev["type"] == "final":
            print(f"  [答案] {ev['payload']['content']}")

    agent = Agent(config=config, registry=registry, on_event=log_event)
    answer, session = agent.run(args.task)

    print(answer)
    if args.verbose:
        print(f"\n(session={session.id}, {len(session.messages)} 条消息, "
              f"{len(session.tool_history())} 次工具调用)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
