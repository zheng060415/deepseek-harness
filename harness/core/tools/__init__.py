"""core/tools/__init__.py —— 工具集中暴露。

三类工具：
- web_search：搜索（发现页面）
- fetch_url：抓取正文（阅读页面）
- extract_links：抽取链接（导航 / 翻页）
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

ALL_TOOLS = [search_tool, fetch_tool, extract_links_tool]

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
    "search_tool",
    "tool",
    "web_search",
]
