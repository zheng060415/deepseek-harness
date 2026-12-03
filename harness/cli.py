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
from .core.tools import ToolRegistry
from .core.term import box, c_blue, c_cyan, c_green, c_magenta, c_red, c_yellow, dim, style

_WIDTH = 72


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


def _banner(task: str) -> None:
    """打印启动标题框。"""
    print()
    print(c_cyan(box("  deepseek-harness", _WIDTH)))
    print(c_magenta("  ◇ 任务") + dim(" ───────────────────────────────"))
    print(c_yellow(f"  ▶ {task}"))
    print(dim("  " + "─" * (_WIDTH - 4)))
    print()


def _truncate(text: str, limit: int = 200) -> str:
    text = text.replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    config = load_config()
    if not config.api_key:
        print(c_red("✗ 错误：未找到 DEEPSEEK_API_KEY，请在项目根目录的 .env 中配置，或设置环境变量。"), file=sys.stderr)
        return 1
    if args.max_iters is not None:
        config.max_iterations = args.max_iters

    registry = ToolRegistry()
    if not args.no_tools:
        # 在 load_config() 之后重新收集工具：这样 .env 里的 DASHSCOPE_API_KEY
        # 已被加载，generate_image 若已配置会被正确纳入（import 时可能还未读到 key）
        from .core.tools import collect_tools
        for t in collect_tools():
            registry.register(t)

    _banner(args.task)

    def log_event(ev: dict) -> None:
        if not args.verbose:
            return
        if ev["type"] == "tool.call":
            p = ev["payload"]
            name = p["name"]
            args_str = str(p["args"])
            # 工具调用卡片
            print(c_blue(f"  ┌─ 工具调用 ── {name}"))
            print(dim(f"  │  参数  {args_str if len(args_str) < 120 else args_str[:120] + '…'}"))
            result_preview = _truncate(str(p["result"]), 160)
            for line in result_preview.split("\n")[:2]:
                print(dim(f"  │  返回  {line}"))
            print(c_blue("  └" + "─" * (_WIDTH - 5)))
        elif ev["type"] == "final":
            print(c_green("  ✔ 已生成最终答案"))

    agent = Agent(config=config, registry=registry, on_event=log_event)
    answer, session = agent.run(args.task)

    # 答案框
    print()
    print(c_green(box("  最终答案", _WIDTH)))
    print(answer)
    print(c_green("  " + "─" * (_WIDTH - 4)))
    if args.verbose:
        print(dim(f"  (session={session.id}, {len(session.messages)} 条消息, "
                  f"{len(session.tool_history())} 次工具调用)"))
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
