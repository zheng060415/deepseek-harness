"""core/tools/image.py —— 图像生成工具 generate_image（多模态输出）。

接阿里百炼 DashScope 的万相文生图（异步任务模式）。

为什么用异步：万相文生图走「提交任务 → 轮询结果」的异步协议
（X-DashScope-Async: enable），一次请求拿到 task_id，再轮询 /api/v1/tasks/{id}
直到 SUCCEEDED。同步接口对部分账号不可用（AccessDenied），异步是标准做法。

配置（.env）：
    DASHSCOPE_API_KEY=sk-xxx              （阿里百炼，bailian.console.aliyun.com）
    DASHSCOPE_IMAGE_MODEL=wanx2.1-t2i-turbo  （可选，默认万相文生图 turbo）
    DASHSCOPE_IMAGE_SIZE=1024*1024        （可选，默认 1024*1024）
    DASHSCOPE_IMAGE_N=1                   （可选，默认 1 张）

未配置 DASHSCOPE_API_KEY 时，本工具会被自动跳过（不注册进 ALL_TOOLS）。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from .registry import tool

_SUBMIT_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis"
_TASK_URL = "https://dashscope.aliyuncs.com/api/v1/tasks/{task_id}"
_POLL_INTERVAL = 3.0
_MAX_WAIT = 120.0


def _post_json(url: str, payload: dict, key: str, extra_headers: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


def _get_json(url: str, key: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


def generate_image(
    prompt: str,
    size: str | None = None,
    n: int = 1,
) -> str:
    """根据文字描述生成图片（异步任务），返回图片 URL（JSON）。

    prompt 越具体越好：建议包含主体、风格、构图、光线、画质（如"高清摄影"）。
    """
    prompt = (prompt or "").strip()
    if not prompt:
        return "生成失败：prompt 不能为空，请描述你想生成的画面。"

    key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not key:
        return "生成失败：未配置 DASHSCOPE_API_KEY"

    model = os.getenv("DASHSCOPE_IMAGE_MODEL", "wanx2.1-t2i-turbo").strip()
    size = (size or os.getenv("DASHSCOPE_IMAGE_SIZE", "1024*1024")).strip()
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 1
    n = max(1, min(n, 4))

    # 1. 提交异步任务
    try:
        submitted = _post_json(
            _SUBMIT_URL,
            {
                "model": model,
                "input": {"prompt": prompt},
                "parameters": {"size": size, "n": n},
            },
            key,
            extra_headers={"X-DashScope-Async": "enable"},
        )
    except RuntimeError as exc:
        return f"生成失败（提交任务）：{exc}"

    task_id = (submitted.get("output") or {}).get("task_id")
    if not task_id:
        return f"生成失败：未返回 task_id —— {json.dumps(submitted, ensure_ascii=False)[:200]}"

    # 2. 轮询直到完成
    elapsed = 0.0
    while elapsed < _MAX_WAIT:
        time.sleep(_POLL_INTERVAL)
        elapsed += _POLL_INTERVAL
        try:
            task = _get_json(_TASK_URL.format(task_id=task_id), key)
        except RuntimeError as exc:
            return f"生成失败（查询任务）：{exc}"
        status = (task.get("output") or {}).get("task_status")
        if status == "SUCCEEDED":
            results = (task.get("output") or {}).get("results") or []
            urls = [r.get("url") for r in results if r.get("url")]
            if not urls:
                return "生成失败：任务成功但未返回图片 URL"
            return json.dumps(
                {"model": model, "prompt": prompt, "size": size, "count": len(urls), "urls": urls},
                ensure_ascii=False,
                indent=2,
            )
        if status in ("FAILED", "CANCELED"):
            detail = (task.get("output") or {}).get("message", "未知错误")
            return f"生成失败：任务 {status} —— {detail}"

    return f"生成失败：任务超过 {int(_MAX_WAIT)} 秒仍未完成（task_id={task_id}）"


def is_available() -> bool:
    """是否已配置 DashScope key（未配置则跳过注册本工具）。"""
    return bool(os.getenv("DASHSCOPE_API_KEY", "").strip())


generate_image_tool = tool(
    name="generate_image",
    description=(
        "根据文字描述生成一张图片（文生图）。当用户需要配图、插画、海报、"
        "概念图，或想把某个创意/场景可视化时使用。返回图片的可访问 URL。"
        "注意：生成需要几十秒，请耐心等待结果。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "画面的详细描述：主体、风格、构图、光线、画质",
            },
            "size": {
                "type": "string",
                "description": "图片尺寸，如 1024*1024 / 720*1280，默认 1024*1024",
            },
            "n": {"type": "integer", "description": "生成张数，1~4，默认 1"},
        },
        "required": ["prompt"],
    },
)(generate_image)
