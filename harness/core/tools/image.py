"""core/tools/image.py —— 图像生成工具 generate_image（多模态输出）。

接阿里百炼 DashScope 的文生图（万相 wanx），走 OpenAI 兼容接口，复用现有
openai 库，无需额外 SDK。

调用模型 images.generate 生成图片，返回可访问的图片 URL（默认临时 URL，
约 24 小时有效）。

配置（.env）：
    DASHSCOPE_API_KEY=sk-xxx          （阿里百炼，bailian.console.aliyun.com）
    DASHSCOPE_IMAGE_MODEL=wanx2.1-t2i-turbo   （可选，默认万相文生图 turbo）
    DASHSCOPE_IMAGE_SIZE=1024*1024    （可选，默认 1024*1024）
    DASHSCOPE_IMAGE_N=1               （可选，默认生成 1 张）

未配置 DASHSCOPE_API_KEY 时，本工具会被自动跳过（不注册进 ALL_TOOLS），
不影响搜索 / 抓取等其它能力。
"""
from __future__ import annotations

import os

from .registry import tool


def _client():
    """惰性创建 OpenAI 兼容的 DashScope 客户端（未配置时抛 RuntimeError）。"""
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未配置 DASHSCOPE_API_KEY，无法生成图片")
    from openai import OpenAI

    return OpenAI(
        api_key=api_key,
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
    )


def generate_image(
    prompt: str,
    size: str | None = None,
    n: int = 1,
) -> str:
    """根据文字描述生成图片，返回图片 URL（JSON）。

    prompt 越具体越好：建议包含主体、风格、构图、光线、画质（如"高清摄影"）。
    """
    prompt = (prompt or "").strip()
    if not prompt:
        return "生成失败：prompt 不能为空，请描述你想生成的画面。"

    model = os.getenv("DASHSCOPE_IMAGE_MODEL", "wanx2.1-t2i-turbo").strip()
    size = (size or os.getenv("DASHSCOPE_IMAGE_SIZE", "1024*1024")).strip()
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 1
    n = max(1, min(n, 4))

    try:
        client = _client()
        resp = client.images.generate(
            model=model,
            prompt=prompt,
            size=size,
            n=n,
        )
    except Exception as exc:  # noqa: BLE001 —— 转成模型可读文本
        return f"生成失败：{str(exc)[:300]}"

    urls = [d.url for d in resp.data if getattr(d, "url", None)]
    if not urls:
        return "生成失败：接口未返回图片 URL"

    import json

    return json.dumps(
        {"model": model, "prompt": prompt, "size": size, "count": len(urls), "urls": urls},
        ensure_ascii=False,
        indent=2,
    )


def is_available() -> bool:
    """是否已配置 DashScope key（未配置则跳过注册本工具）。"""
    return bool(os.getenv("DASHSCOPE_API_KEY", "").strip())


generate_image_tool = tool(
    name="generate_image",
    description=(
        "根据文字描述生成一张图片（文生图）。当用户需要配图、插画、海报、"
        "概念图，或想把某个创意/场景可视化时使用。返回图片的可访问 URL。"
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
