"""core/tools/__init__.py —— 工具集中暴露。

四类工具：
- web_search：搜索（发现页面）
- fetch_url：抓取正文（阅读页面）
- extract_links：抽取链接（导航 / 翻页）
- generate_image：文生图（多模态输出，需 DASHSCOPE_API_KEY，未配置则自动跳过）
"""
from .registry import Tool, ToolRegistry, tool
from .search import search_tool, web_search
from .web import (
    DEFAULT_RETRIES,
    FetchError,
    extract_links,
    extract_links_tool,
    fetch_tool,
    fetch_url,
)
from .image import generate_image, generate_image_tool, is_available as _img_available

ALL_TOOLS = [search_tool, fetch_tool, extract_links_tool]
# 图像生成是可选的：没配 DASHSCOPE_API_KEY 就不注册，避免模型徒劳地调用
if _img_available():
    ALL_TOOLS.append(generate_image_tool)

__all__ = [
    "ALL_TOOLS",
    "DEFAULT_RETRIES",
    "FetchError",
    "Tool",
    "ToolRegistry",
    "extract_links",
    "extract_links_tool",
    "fetch_tool",
    "fetch_url",
    "generate_image",
    "generate_image_tool",
    "search_tool",
    "tool",
    "web_search",
]
