"""runner.py —— 把 agent 接进 Harness Bench 这类评测平台的适配入口。

评测平台（Runner）本质上是「出题 → 收答案 → 打分」的裁判，它需要一种
机器可读、无人值守的接口来调用你的 agent。本文件提供三种通用接入方式，
覆盖绝大多数 agent 评测平台的协议：

1. 标准输入输出（stdio）：每行一个 JSON 任务，输出一行 JSON 答案
   —— 对应「命令行 / 脚本」类 Runner（Harness Bench 常见做法）
2. 本地 HTTP 服务：POST /run {"task": "..."} → {"answer": "..."}
   —— 对应「HTTP / API」类 Runner
3. 直接调用：Agent.run() 函数式接口，供 SDK 类 Runner import

无论平台用哪种，核心都是同一套：
    读任务 → Agent.run(task) → 输出纯 JSON（不含终端彩色/边框）

用法示例：
    # stdio 模式：逐行读 JSON 任务
    echo '{"task": "搜索今天的科技新闻"}' | python -m harness.runner

    # 一次性单任务（评测平台常按次调用）
    python -m harness.runner --task "搜索今天的科技新闻"

    # HTTP 服务模式
    python -m harness.runner --serve --port 7861
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .config import load_config
from .core import Agent
from .core.tools import ToolRegistry, collect_tools


def build_agent(max_iters: int | None = None) -> Agent:
    """构建一个带全部工具、配置就绪的 agent。"""
    config = load_config()
    if not config.api_key:
        raise RuntimeError("未找到 DEEPSEEK_API_KEY，请在 .env 中配置")
    if max_iters is not None:
        config.max_iterations = max_iters

    registry = ToolRegistry()
    for t in collect_tools():
        registry.register(t)
    return Agent(config=config, registry=registry)


def run_task(task: str, max_iters: int | None = None) -> dict[str, Any]:
    """执行单个任务，返回结构化结果（供 stdio / HTTP / SDK 复用）。"""
    agent = build_agent(max_iters=max_iters)
    answer, session = agent.run(task)
    return {
        "task": task,
        "answer": answer,
        "tool_calls": len(session.tool_history()),
        "messages": len(session.messages),
    }


# ---------------------------------------------------------------- 方式 1：stdio
def _stdio_mode(max_iters: int | None = None) -> int:
    """逐行读 JSON 任务，逐行输出 JSON 结果。任务为 EOF 或空行时退出。"""
    agent = build_agent(max_iters=max_iters)  # 复用同一 agent，保持会话可续（如平台要求）
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            # 非 JSON 视为纯文本任务（更宽容）
            payload = {"task": line}
        task = payload.get("task") or payload.get("query") or payload.get("input") or ""
        if not task:
            result = {"error": "缺少 task/query/input 字段"}
        else:
            try:
                answer, session = agent.run(task)
                result = {
                    "task": task,
                    "answer": answer,
                    "tool_calls": len(session.tool_history()),
                }
            except Exception as exc:  # noqa: BLE001
                result = {"task": task, "error": str(exc)}
        sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


# ---------------------------------------------------------------- 方式 2：HTTP
def _serve_mode(port: int, max_iters: int | None = None) -> int:
    """纯标准库 HTTP 服务：POST /run 收题、返 JSON 答案；GET /health 探活。"""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    agent = build_agent(max_iters=max_iters)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, data: dict[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path in ("/health", "/healthz"):
                self._send_json(200, {"status": "ok"})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path not in ("/run", "/chat", "/"):
                self._send_json(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b""
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                self._send_json(400, {"error": "请求体必须是 JSON"})
                return
            task = payload.get("task") or payload.get("query") or payload.get("input") or ""
            if not task:
                self._send_json(400, {"error": "缺少 task/query/input 字段"})
                return
            try:
                answer, session = agent.run(task)
                self._send_json(200, {
                    "task": task,
                    "answer": answer,
                    "tool_calls": len(session.tool_history()),
                })
            except Exception as exc:  # noqa: BLE001
                self._send_json(500, {"task": task, "error": str(exc)})

        def log_message(self, *args: Any) -> None:  # 静默，避免污染平台日志
            pass

    server = HTTPServer(("127.0.0.1", port), Handler)
    print(f"runner HTTP 服务已启动：http://127.0.0.1:{port}/run", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="harness.runner",
        description="Harness Bench 等评测平台的 agent 适配入口",
    )
    p.add_argument("--task", help="一次性执行单个任务并输出 JSON")
    p.add_argument("--serve", action="store_true", help="启动本地 HTTP 服务模式")
    p.add_argument("--port", type=int, default=7861, help="HTTP 服务端口（默认 7861）")
    p.add_argument("--max-iters", type=int, default=None, help="最大迭代轮数")
    args = p.parse_args(argv)

    if args.serve:
        return _serve_mode(args.port, args.max_iters)

    if args.task:
        try:
            result = run_task(args.task, max_iters=args.max_iters)
        except Exception as exc:  # noqa: BLE001
            result = {"task": args.task, "error": str(exc)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    # 默认 stdio 模式
    return _stdio_mode(args.max_iters)


if __name__ == "__main__":
    raise SystemExit(main())
