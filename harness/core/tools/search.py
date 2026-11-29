"""core/tools/search.py —— 网络搜索工具 web_search（多后端自动降级）。

与 web.py（抓取）互补：先用 web_search 找到相关页面，再用 fetch_url / extract_links
深入抓取。搜索是「发现」，抓取是「阅读」。

后端选型（按顺序尝试，任一个拿到结果即返回，全部失败才报错）：
1. Tavily —— 专为 AI agent 设计，结果结构化、中文好（需 TAVILY_API_KEY）
2. ddgs   —— 免费、无需 key，聚合多个搜索引擎（依赖 ddgs 包）
3. Bing   —— 抓 Bing 网页版结果页（免费，无需 key）
4. Baidu  —— 抓百度网页版结果页（国内网络兜底：大陆版 Bing 对中文查询常只返回
             首页/下载页，此时由百度补齐）

为什么要逐级降级：网络环境差异很大（代理、DNS 限制、区域重定向），单后端很容易
「静默返回无关结果」或整体失败。降级链保证多数网络下都能拿到可用结果，结果里用
source 标明实际后端；全失败时给出逐后端诊断，方便模型决定是否重试。
"""
from __future__ import annotations

import html
import json
import os
import re
from typing import Any

import requests
from bs4 import BeautifulSoup

from .registry import tool

_DEFAULT_MAX = 8
_MAX_LIMIT = 20
_SNIPPET_LIMIT = 300

_TAVILY_URL = "https://api.tavily.com/search"
_BING_URL = "https://www.bing.com/search"
_BAIDU_URL = "https://www.baidu.com/s"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

_TAVILY_TIMEOUT = 20
_HTML_TIMEOUT = 12

# 结果链接里出现这些片段基本可以判定是广告/推广位（内联推广、百度推广跳转等）
_AD_MARKERS = ("baidu.php", "baidu.com/baidu.php", "ecpm", "union-click", "pos=ad", "utm_source=ad")


def _is_ad(title: str, url: str) -> bool:
    """粗略判定广告位：广告会污染「搜索发现」这一步，宁可错杀。"""
    lowered = f"{title} {url}".lower()
    if any(marker in lowered for marker in _AD_MARKERS):
        return True
    return "广告" in title[-4:] or "推广" in title[-4:]


class SearchError(RuntimeError):
    """某个搜索后端失败。消息是给模型看的诊断，而不是堆栈。"""

    def __init__(self, backend: str, detail: str) -> None:
        self.backend = backend
        self.detail = detail
        super().__init__(f"[{backend}] {detail}")


def _clean_query(query: str) -> str:
    """折叠空白（模型偶尔会带换行，直接拼进 URL 会出错）。"""
    return re.sub(r"\s+", " ", query or "").strip()


def _clean_text(text: str, limit: int = _SNIPPET_LIMIT) -> str:
    """压成单行纯文本并截断，同时反转义 HTML 实体（&amp; → &）。"""
    flattened = re.sub(r"\s+", " ", html.unescape(text or "")).strip()
    return flattened[:limit]


def _dedupe(results: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    """按 URL 去重并截断；丢弃广告位、无标题或非 http(s) 的脏数据。"""
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in results:
        url = (item.get("url") or "").strip()
        title = (item.get("title") or "").strip()
        if not url or not title or not url.startswith(("http://", "https://")):
            continue
        if _is_ad(title, url) or url in seen:
            continue
        seen.add(url)
        unique.append({"title": title, "url": url, "snippet": item.get("snippet") or ""})
        if len(unique) >= limit:
            break
    return unique


def _request_text(
    url: str, params: dict[str, Any], backend: str, timeout: int = _HTML_TIMEOUT
) -> str:
    """GET 结果页并返回文本；失败统一转成带诊断的 SearchError。"""
    try:
        resp = requests.get(url, params=params, headers=_HEADERS, timeout=timeout)
        resp.raise_for_status()
    except requests.exceptions.Timeout as exc:
        raise SearchError(backend, f"请求超时（{timeout}s）—— {exc}") from exc
    except requests.exceptions.RequestException as exc:
        raise SearchError(backend, f"请求失败 —— {exc}") from exc
    resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


# ---------------------------------------------------------------- 后端 1：Tavily
def _tavily_search(query: str, limit: int) -> list[dict[str, str]]:
    """调用 Tavily 官方 API 搜索，返回标准化结果列表。"""
    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        raise SearchError("tavily", "未配置 TAVILY_API_KEY")
    try:
        resp = requests.post(
            _TAVILY_URL,
            json={
                "api_key": api_key,
                "query": query,
                "max_results": limit,
                "search_depth": "basic",
            },
            timeout=_TAVILY_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.RequestException as exc:
        raise SearchError("tavily", f"请求失败 —— {exc}") from exc
    except ValueError as exc:  # 响应不是合法 JSON
        raise SearchError("tavily", "返回内容不是合法 JSON") from exc

    results = [
        {
            "title": _clean_text(r.get("title", ""), limit=200),
            "url": r.get("url", ""),
            "snippet": _clean_text(r.get("content", "")),
        }
        for r in data.get("results") or []
    ]
    return _dedupe(results, limit)


# ---------------------------------------------------------------- 后端 2：ddgs
def _ddgs_search(query: str, limit: int) -> list[dict[str, str]]:
    """用 ddgs（DuckDuckGo 系聚合库）搜索；未安装或上游全超时则抛 SearchError。"""
    try:
        from ddgs import DDGS  # 延迟导入：没装也不影响 Tavily / Bing 后端
    except ImportError as exc:
        raise SearchError("ddgs", "未安装 ddgs 包（pip install ddgs）") from exc

    try:
        # ddgs 9.x：DDGS(timeout=...).text(...)，结果键为 title / href / body
        raw = DDGS(timeout=_HTML_TIMEOUT).text(query, max_results=limit)
    except Exception as exc:
        raise SearchError("ddgs", f"搜索失败 —— {str(exc)[:200]}") from exc

    results = [
        {
            "title": _clean_text(r.get("title", ""), limit=200),
            "url": r.get("href") or r.get("url") or "",
            "snippet": _clean_text(r.get("body") or r.get("snippet") or ""),
        }
        for r in raw or []
    ]
    return _dedupe(results, limit)


# ---------------------------------------------------------------- 后端 3：Bing
def _bing_search(query: str, limit: int) -> list[dict[str, str]]:
    """抓 Bing 网页版结果页（li.b_algo）。无结果通常意味着被重定向到验证/首页。"""
    text = _request_text(_BING_URL, {"q": query, "count": limit, "setlang": "zh-hans"}, "bing")
    soup = BeautifulSoup(text, "html.parser")

    results: list[dict[str, str]] = []
    for li in soup.select("li.b_algo"):
        a = li.select_one("h2 a") or li.select_one("a[href]")
        if not a or not a.get("href"):
            continue
        snippet_el = li.select_one(".b_caption p, .b_caption, .b_lineclamp2, p")
        results.append(
            {
                "title": _clean_text(a.get_text(" ", strip=True), limit=200),
                "url": a["href"],
                "snippet": _clean_text(snippet_el.get_text(" ", strip=True) if snippet_el else ""),
            }
        )
    return _dedupe(results, limit)


# ---------------------------------------------------------------- 后端 4：Baidu
# 百度结果的真实地址藏在跳转页里，且该跳转页常用 GBK 编码，requests 解析 Location
# 头时会抛 UnicodeDecodeError（`allow_redirects` 拦不住）。因此不跟随跳转，自己解码。
_BAIDU_JUMP_MARKERS = ("baidu.php", "link?url=")


def _baidu_jump(raw) -> str | None:
    """从跳转页内容（bytes 或已解码文本）里抠出真实地址，找不到返回 None。"""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("gbk", "replace")
    else:
        text = raw or ""

    # 1) JS 跳转：window.location.replace("...") / self.location="..."
    for pattern in (
        r"""location\.replace\(\s*["']([^"']+)["']""",
        r"""location(?:\.href)?\s*=\s*["']([^"']+)["']""",
        r"""URL=\s*['"]?([^'"\s>]+)""",
    ):
        match = re.search(pattern, text, re.I)
        if match:
            return html.unescape(match.group(1))
    # 2) <meta http-equiv="refresh" content="0;url=...">
    match = re.search(r"""content=["'][^"']*url=([^"'>]+)""", text, re.I)
    if match:
        return html.unescape(match.group(1)).strip()
    return None


def _baidu_unwrap(href: str, query: str = "") -> str:
    """把百度跳转链接还原成真实地址；还原失败则保留可用的跳转链接。

    百度链接常校验 Referer 与 UA，缺 Referer 会被重定向回首页（等同于广告页），
    所以这里带上和结果页一致的 UA + Referer。
    """
    if not any(marker in href for marker in _BAIDU_JUMP_MARKERS):
        return href

    headers = {**_HEADERS, "Referer": f"{_BAIDU_URL}?wd={query or ''}"}
    try:
        resp = requests.get(href, headers=headers, timeout=6, allow_redirects=False)
        target = _baidu_jump(resp.content)
    except Exception:  # noqa: BLE001 —— 跳转解析失败不应影响搜索结果本身
        return href

    if not target or not target.startswith(("http://", "https://")):
        return href
    # 跳回百度自家页面说明没还原成功（多为广告或已失效），此时保留原跳转链接
    if "baidu.com" in target and "link?url=" not in target:
        return href
    return target


def _baidu_search(query: str, limit: int) -> list[dict[str, str]]:
    """抓百度网页版结果页（h3 > a）。国内网络下的兜底后端。"""
    text = _request_text(_BAIDU_URL, {"wd": query, "rn": limit}, "baidu")
    soup = BeautifulSoup(text, "html.parser")

    results: list[dict[str, str]] = []
    for h3 in soup.select("h3"):
        a = h3.find("a")
        if not a or not a.get("href"):
            continue
        # 摘要通常在 h3 后面的 span / div 里，就近取一段
        snippet_el = h3.find_next(["span", "div"])
        results.append(
            {
                "title": _clean_text(a.get_text(" ", strip=True), limit=200),
                "url": _baidu_unwrap(a["href"], query),
                "snippet": _clean_text(snippet_el.get_text(" ", strip=True) if snippet_el else ""),
            }
        )
        if len(_dedupe(results, limit)) >= limit:
            break
    return _dedupe(results, limit)


# ---------------------------------------------------------------- 编排
# 顺序即优先级。可用 HARNESS_SEARCH_BACKEND 覆盖（逗号分隔，如 "bing,baidu"）。
_BACKENDS: dict[str, Any] = {
    "tavily": _tavily_search,
    "ddgs": _ddgs_search,
    "bing": _bing_search,
    "baidu": _baidu_search,
}
_DEFAULT_ORDER = ("tavily", "ddgs", "bing", "baidu")


def _backend_order() -> list[str]:
    """解析 HARNESS_SEARCH_BACKEND 覆盖项；非法值忽略，全非法则回退默认链。"""
    override = os.getenv("HARNESS_SEARCH_BACKEND", "").strip()
    if not override:
        return list(_DEFAULT_ORDER)
    names = [n.strip().lower() for n in override.split(",") if n.strip()]
    valid = [n for n in names if n in _BACKENDS]
    return valid or list(_DEFAULT_ORDER)


def _format_query(query: str, results: list[dict[str, str]], source: str) -> str:
    return json.dumps(
        {"query": query, "count": len(results), "source": source, "results": results},
        ensure_ascii=False,
        indent=2,
    )


_RELEVANCE_PREFERRED = {
    "en": ("bing", "ddgs"),
    "zh": ("baidu", "ddgs"),
}


def _ordered_backends(query: str) -> list[str]:
    """把与查询语言更匹配的后端提到前面（Tavily 有 key 时始终第一）。

    实测：大陆版 Bing 对英文查询效果好、对中文查询常只返回首页/下载页；百度反之。
    Tavily 两边都稳，所以有 key 时它永远优先，不需要看语言。
    """
    order = _backend_order()
    if "tavily" in order and os.getenv("TAVILY_API_KEY", "").strip():
        return order

    lang = "zh" if re.search(r"[\u4e00-\u9fff]", query) else "en"
    preferred = _RELEVANCE_PREFERRED[lang]
    front = [name for name in preferred if name in order]
    return front + [name for name in order if name not in front]


def _failure_message(query: str, errors: list[SearchError]) -> str:
    detail = "；".join(str(e) for e in errors) or "没有可用后端"
    return (
        f"搜索失败（query={query!r}）：所有后端都未返回结果。\n"
        f"逐后端诊断：{detail}。\n"
        "建议：换个更具体的问法后重试，或配置 TAVILY_API_KEY、"
        "用 HARNESS_SEARCH_BACKEND 指定可用后端；若已有具体网址，可直接用 fetch_url 抓取。"
    )


def web_search(query: str, max_results: int = _DEFAULT_MAX) -> str:
    """搜索网页，返回标题 + 链接 + 摘要的 JSON 列表。

    按 Tavily → ddgs → Bing → Baidu 顺序降级，第一个有结果的后端即返回。
    全部失败时返回带逐后端诊断与建议的文本，供模型决策。
    """
    q = _clean_query(query)
    if not q:
        return "搜索失败：query 不能为空。请提供具体的关键词。"

    try:
        limit = int(max_results)
    except (TypeError, ValueError):
        limit = _DEFAULT_MAX
    limit = max(1, min(limit, _MAX_LIMIT))

    errors: list[SearchError] = []
    for name in _ordered_backends(q):
        try:
            results = _BACKENDS[name](q, limit)
        except SearchError as exc:
            errors.append(exc)
            continue
        except Exception as exc:  # noqa: BLE001 —— 解析逻辑遇到改版也不拖垮整体搜索
            errors.append(SearchError(name, f"意外错误 —— {str(exc)[:200]}"))
            continue

        if results:
            return _format_query(q, results, name)
        errors.append(SearchError(name, "未返回结果（可能触发验证页或结果页结构改版）"))

    return _failure_message(q, errors)


search_tool = tool(
    name="web_search",
    description=(
        "搜索网页，返回与关键词相关的标题、链接和摘要（JSON）。"
        "当需要查找信息、了解某个主题、或找到要抓取的页面时使用；"
        "搜到结果后可用 fetch_url 抓取具体页面正文。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "搜索关键词，尽量具体"},
            "max_results": {
                "type": "integer",
                "description": f"最多返回多少条结果，默认 {_DEFAULT_MAX}，上限 20",
            },
        },
        "required": ["query"],
    },
)(web_search)
