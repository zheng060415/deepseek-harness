"""core/agent-loop.py —— agent 主循环（最简实现）。

对齐老师示例中 agent-loop 的角色：一轮一轮推进
（请求 LLM → 解析 tool_calls → 执行工具 → 回填结果 → 继续），
直到给出最终答案或达到最大轮数。每轮产生事件写入 Session。

保持「足够简单」：这里只做三件事——思考、调工具、观察结果，
不做去重、限流、缓存等任何超出最小闭环的逻辑。
"""
from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .llm import LLMClient
from .session import Session
from .tools import ToolRegistry
from .types import Message


def _parse_args(raw: str | None) -> tuple[dict[str, Any], str | None]:
    """解析模型给出的参数 JSON，返回 (args, 错误说明)。错误不抛异常，交给模型自我修正。"""
    if not raw or not raw.strip():
        return {}, None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        return {}, f"参数不是合法 JSON（{e}），请修正后重新调用"
    if not isinstance(parsed, dict):
        return {}, f"参数应为 JSON 对象，实际收到 {type(parsed).__name__}"
    return parsed, None


def _run_tool(registry: ToolRegistry, name: str, args: dict[str, Any]) -> str:
    """真正执行一次工具，把所有失败都转成模型可读的文本。"""
    t = registry.get(name)
    if t is None:
        return f"错误：未知工具 {name}，可用工具：{', '.join(registry.names()) or '（无）'}"
    try:
        return str(t.run(**args))
    except TypeError as e:
        return f"工具参数不匹配：{e}"
    except Exception as e:  # noqa: BLE001
        return f"工具执行出错：{e}"


def run_loop(
    session: Session,
    client: LLMClient,
    registry: ToolRegistry,
    max_iterations: int = 10,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> str:
    """在给定会话上运行 agent 循环，返回最终答案文本。

    前置条件：session.messages 已包含 system + user 消息。
    """

    def emit(ev: dict[str, Any]) -> None:
        session.emit(ev.get("type", "unknown"), ev.get("payload"))
        if on_event:
            on_event(ev)

    for _ in range(max_iterations):
        session.repair()  # 发送前自愈消息序列
        resp = client.chat(session.openai_messages(), tools=registry.all_schemas() or None)
        msg = resp.choices[0].message

        # 最终答案
        if msg.content and not msg.tool_calls:
            emit({"type": "final", "payload": {"content": msg.content}})
            return msg.content

        # 工具调用
        if msg.tool_calls:
            tool_calls = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
            session.add(Message(role="assistant", content=msg.content, tool_calls=tool_calls))

            # 并发执行同一轮里的多个工具调用，缩短多工具任务的总耗时。
            # 单个工具调用仍走 _run_tool；无并发时退化为串行，行为不变。
            def _execute(tc: dict[str, Any]) -> tuple[str, str, dict[str, Any], str]:
                name = tc["function"]["name"]
                args, arg_error = _parse_args(tc["function"]["arguments"])
                result = f"错误：{arg_error}" if arg_error else _run_tool(registry, name, args)
                return name, args, str(result)

            if len(tool_calls) == 1:
                executed = [_execute(tool_calls[0])]
            else:
                with ThreadPoolExecutor(max_workers=len(tool_calls)) as pool:
                    executed = list(pool.map(_execute, tool_calls))

            for tc, (name, args, result) in zip(tool_calls, executed):
                emit({"type": "tool.call", "payload": {"name": name, "args": args, "result": result}})
                session.add(Message(role="tool", tool_call_id=tc["id"], content=result))
            continue

        # 模型既没内容也没调用工具 —— 视为结束
        emit({"type": "final", "payload": {"content": ""}})
        return ""

    emit({"type": "max_iterations", "payload": {"limit": max_iterations}})

    # 轮数用尽：不带工具再问一次，让模型基于已收集的信息立即给出总结。
    # 这比直接报"任务未完成"好得多 —— 前面几十秒的工具调用不会白费。
    # 关键：要显式追加一条指令，否则模型可能还想调工具，把工具调用的
    # 原始标记（DSML）当文本吐出来（实测踩过的坑）。
    msgs = session.openai_messages()
    msgs.append({
        "role": "user",
        "content": (
            "（系统提示：迭代轮数已达上限，工具已全部停用。）"
            "请立即停止调用任何工具，直接基于以上已收集的信息输出最终答案。"
            "要求：给出明确结论；如有相关网页/视频，务必附上具体链接；用中文。"
        ),
    })
    try:
        resp = client.chat(msgs, tools=None)
        content = (resp.choices[0].message.content or "").strip()
    except Exception:  # noqa: BLE001 —— 兜底：连总结都失败才返回占位文本
        content = ""
    if not content:
        content = "（达到最大迭代次数，且未能生成总结。已收集的信息保留在会话中，可继续追问。）"
    emit({"type": "final", "payload": {"content": content}})
    return content
