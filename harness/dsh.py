"""dsh.py —— Harness Bench 评测用的 Headless Agent 入口（deepseek-harness 缩写）。

符合 Harness Bench 的「接入 Agent」协议（见平台文档 #docs/agent）：

    程序名 --baseurl <模型地址> --key <临时凭据> prompt "<完整提示词>"

运行时由 Runner 填入参数，Agent 在本题独立临时目录启动。本程序需要：
1. 解析固定的 6 个参数（--baseurl、--key、prompt 子命令、一个字符串）
2. 用平台给的 baseurl + key 调 /chat/completions（OpenAI 兼容），模型由平台指定
3. 在标准输出用 <hb_result> ... </hb_result> 包住最终 JSON：
       {"answer": "...", "outputs": [...], "trace": "<绝对路径>.jsonl"}
4. 以状态码 0 退出；失败时以非零状态码退出

轨迹文件 trace：UTF-8 的 .jsonl，每行一个消息/工具调用对象，字段：
    seq(0起连续) turn(1起) time(Unix毫秒) role(system/user/context/assistant/tool)
    content(正文) / name+arguments+result(工具调用)

说明：模型对话走平台的 baseurl+key；web 搜索等工具仍走本地配置（Tavily key 等），
因为搜索是「本地工具能力」，不依赖平台模型服务。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid

from openai import OpenAI

# 项目根目录（dsh.cmd 会设置 HARNESS_ENV_FILE；兜底用本文件位置推断）
_PROJECT_DIR = os.environ.get("HARNESS_ENV_FILE") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"
)

# 默认模型名：平台网关按 key 路由，model 字段给一个常规名避免空值被拒
_DEFAULT_MODEL = "deepseek-chat"


def _now_ms() -> int:
    return int(time.time() * 1000)


def parse_args(argv: list[str]) -> tuple[str, str, str]:
    """解析 Runner 传来的固定参数，返回 (baseurl, key, prompt)。

    约定顺序：--baseurl <url> --key <key> prompt "<prompt>"，共 6 个 token。
    prompt 是子命令，后面只接一个字符串（可能含空格/换行/附件链接）。
    """
    # 用 argparse 解析 --baseurl 和 --key，剩余部分手工取 prompt
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--baseurl", required=True)
    p.add_argument("--key", required=True)
    args, rest = p.parse_known_args(argv)

    if not rest or rest[0] != "prompt":
        raise SystemExit("用法：dsh --baseurl <url> --key <key> prompt \"<提示词>\"")
    prompt = " ".join(rest[1:]) if len(rest) > 1 else ""
    if not prompt:
        raise SystemExit("prompt 不能为空")
    return args.baseurl, args.key, prompt


class TraceWriter:
    """按 Harness Bench 轨迹规范写 .jsonl。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self.seq = 0
        self.turn = 0  # 首轮前系统提示用 0
        self._f = open(path, "w", encoding="utf-8")

    def write(self, role: str, content: str = "", **extra: object) -> None:
        rec: dict[str, object] = {
            "seq": self.seq,
            "turn": self.turn,
            "time": _now_ms(),
            "role": role,
            "content": content,
        }
        rec.update(extra)
        self._f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._f.flush()
        self.seq += 1

    def close(self) -> None:
        self._f.close()


def build_client(baseurl: str, key: str) -> OpenAI:
    """基于平台 baseurl+key 建 OpenAI 客户端。baseurl 指向 /chat/completions 的父级。"""
    # baseurl 形如 https://bench.ainami.tech/model/v1 —— 去掉尾部分段以匹配 OpenAI SDK 约定
    url = baseurl.rstrip("/")
    # OpenAI SDK 会自动拼 /chat/completions，所以 base_url 应为 .../v1 这一级
    return OpenAI(api_key=key, base_url=url)


def run_agent(baseurl: str, key: str, prompt: str, trace: TraceWriter) -> str:
    """极简 agent：带工具循环，直到给最终答案。复用 harness 的工具能力。"""
    # 加载本地工具配置（Tavily key 等）——必须从项目目录显式加载，
    # 因为 Runner 启动 agent 时 cwd 是独立临时目录，dotenv 默认找不到 .env
    try:
        from dotenv import load_dotenv

        load_dotenv(_PROJECT_DIR, override=True)
    except Exception:  # noqa: BLE001 —— dotenv 缺失不致命，搜索还有降级后端
        pass

    from harness.core.tools import collect_tools
    from harness.core.tools.registry import ToolRegistry

    registry = ToolRegistry()
    for t in collect_tools():
        registry.register(t)

    client = build_client(baseurl, key)
    deadline = time.time() + 150  # 总时间预算 150s（平台限时 180s，留缓冲强制收尾）

    system_prompt = (
        "你是一个能够使用工具完成任务的 agent。"
        "当需要外部信息时调用提供的工具（web_search / fetch_url / extract_links）。"
        "凡涉及时效性事实（人物近况、新闻、实时数据、'今天/最新'类）必须先搜索核实。"
        "最终答案直接以自然语言输出，不要再调用工具。"
    )

    messages: list[dict[str, object]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]

    trace.write("system", system_prompt)  # turn 0：首轮前的系统提示
    trace.turn = 1
    trace.write("user", prompt)

    max_iters = 8
    for _ in range(max_iters):
        resp = client.chat.completions.create(
            model=os.getenv("HARNESS_BENCH_MODEL", ""),
            messages=messages,  # type: ignore[arg-type]
            tools=registry.all_schemas() or None,
            temperature=0.0,
        )
        msg = resp.choices[0].message

        # 最终答案
        if msg.content and not msg.tool_calls:
            trace.write("assistant", msg.content)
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
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": tool_calls,
            })
            trace.write("assistant", msg.content or "")
            for tc in msg.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                tool = registry.get(name)
                try:
                    result = str(tool.run(**args)) if tool else f"错误：未知工具 {name}"
                except Exception as exc:  # noqa: BLE001
                    result = f"工具执行出错：{exc}"
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
                trace.write("tool", "", name=name, arguments=args, result=result)
            continue

        # 空内容且无工具调用 —— 视为结束
        return msg.content or ""

    # 轮数/时间用尽：强制总结
    messages.append({
        "role": "user",
        "content": "（迭代轮数已达上限，工具已停用）请直接基于已收集信息输出最终答案，附上相关链接。",
    })
    resp = client.chat.completions.create(
        model=os.getenv("HARNESS_BENCH_MODEL", _DEFAULT_MODEL),
        messages=messages,  # type: ignore[arg-type]
        timeout=30,
    )
    content = resp.choices[0].message.content or ""
    trace.write("assistant", content)
    return content


def main(argv: list[str] | None = None) -> int:
    baseurl, key, prompt = parse_args(argv if argv is not None else sys.argv[1:])

    # 在本题工作目录（Runner 的临时目录 = 当前目录）下写轨迹文件
    cwd = os.getcwd()
    trace_path = os.path.join(cwd, f"trace_{uuid.uuid4().hex[:8]}.jsonl")
    trace = TraceWriter(trace_path)

    try:
        answer = run_agent(baseurl, key, prompt, trace)
    except Exception as exc:  # noqa: BLE001
        trace.write("assistant", f"[错误] {exc}")
        trace.close()
        # 输出一个带错误信息的结果，仍走协议
        result = {
            "answer": f"（运行出错：{exc}）",
            "outputs": [],
            "trace": trace_path,
        }
        sys.stdout.write("<hb_result>\n" + json.dumps(result, ensure_ascii=False) + "\n</hb_result>\n")
        sys.stdout.flush()
        return 1
    trace.close()

    result = {
        "answer": answer,
        "outputs": [],
        "trace": trace_path,
    }
    # 用 <hb_result> 包裹输出
    sys.stdout.write("<hb_result>\n" + json.dumps(result, ensure_ascii=False) + "\n</hb_result>\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
