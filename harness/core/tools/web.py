"""core/tools/ —— 爬虫工具：fetch_url / extract_links（requests + BeautifulSoup）。

两个工具共用同一条抓取路径 `_fetch_soup()`：统一 UA、超时、编码推断、重试与错误语义化，
让 fetch_url（读正文）和 extract_links（找下一步链接）行为一致。
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .registry import tool

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}

_TEXT_LIMIT = 6000

# 默认重试策略：只对可恢复错误重试，确定性错误（403/404）直接失败，避免白等。
DEFAULT_RETRIES = 2
_RETRY_BACKOFF = 0.8
_MAX_SLEEP = 5.0

# 这些状态码代表「等一会儿可能就好了」，值得重试
_RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """抓取失败。消息本身就是给模型看的诊断 + 建议，而不是堆栈。"""

    def __init__(
        self,
        url: str,
        kind: str,
        detail: str,
        advice: str,
        status: int | None = None,
        retryable: bool = False,
    ) -> None:
        self.url = url
        self.kind = kind
        self.detail = detail
        self.advice = advice
        self.status = status
        self.retryable = retryable
        super().__init__(f"[{kind}] {url} —— {detail}。建议：{advice}")


def _diagnose(resp: requests.Response, url: str) -> FetchError:
    """把 HTTP 错误状态码翻译成模型能据此决策的诊断信息。"""
    code = resp.status_code
    if code == 429:
        return FetchError(
            url, "被限速", "服务器返回 429（请求过于频繁）",
            "降低抓取频率或稍后再试；若是批量抓取请减少并发与页数",
            status=code, retryable=True,
        )
    if code in (401, 403):
        return FetchError(
            url, "拒绝访问", f"服务器返回 {code}（拒绝访问，常见于反爬或需要登录）",
            "换一个页面继续，通常需要登录或该站禁止自动抓取；不要用相同参数反复重试",
            status=code, retryable=False,
        )
    if code in (404, 410):
        return FetchError(
            url, "页面不存在", f"服务器返回 {code}（资源不存在或已删除）",
            "检查 URL 是否拼写错误，或先用 extract_links 从上级页面找回正确地址",
            status=code, retryable=False,
        )
    if code >= 500:
        return FetchError(
            url, "服务器错误", f"服务器返回 {code}（服务端暂时异常）",
            "稍后重试，或改用同一内容的其他来源",
            status=code, retryable=True,
        )
    if code in (408, 425):
        return FetchError(
            url, "请求超时", f"服务器返回 {code}",
            "稍后重试或增大 timeout",
            status=code, retryable=True,
        )
    return FetchError(
        url, "请求失败", f"服务器返回 {code}",
        "检查 URL 是否正确；如需重试可增大 retries",
        status=code, retryable=False,
    )


def _diagnose_exception(exc: Exception, url: str) -> FetchError:
    """把传输层异常翻译成诊断信息。"""
    if isinstance(exc, requests.exceptions.Timeout):
        return FetchError(
            url, "请求超时", f"超过 {getattr(exc, 'args', ('',))[0] or '设定'} 时间未响应",
            "增大 timeout 参数，或稍后重试", retryable=True,
        )
    if isinstance(exc, requests.exceptions.SSLError):
        return FetchError(
            url, "证书错误", "TLS 证书校验失败",
            "该站证书有问题，换用其他来源，不要绕过校验", retryable=False,
        )
    if isinstance(exc, requests.exceptions.ConnectionError):
        return FetchError(
            url, "连接失败", "无法建立连接（域名不存在、网络不通或被阻断）",
            "确认域名拼写与网络连通性；多次失败请换其他来源", retryable=True,
        )
    if isinstance(exc, requests.exceptions.InvalidURL):
        return FetchError(
            url, "URL 非法", "URL 格式无法解析",
            "检查 URL 是否以 http/https 开头且没有多余空格", retryable=False,
        )
    if isinstance(exc, requests.exceptions.RequestException):
        return FetchError(
            url, "请求异常", str(exc)[:200],
            "换其他来源或稍后重试", retryable=False,
        )
    raise exc


def _sleep_seconds(attempt: int, resp: requests.Response | None) -> float:
    """退避时长：优先尊重 Retry-After，否则指数退避，并设上限。"""
    if resp is not None:
        header = resp.headers.get("Retry-After")
        if header:
            try:
                return min(float(header), _MAX_SLEEP)
            except (TypeError, ValueError):
                pass  # Retry-After 也可能是 HTTP-date，忽略并按退避处理
    return min(_RETRY_BACKOFF * (2 ** attempt), _MAX_SLEEP)


def _fetch_soup(
    url: str,
    timeout: int = 15,
    retries: int = DEFAULT_RETRIES,
    _sleep: Callable[[float], None] = time.sleep,
) -> BeautifulSoup:
    """请求 URL 并解析成 soup（已剔除 script / style / noscript）。

    只对可恢复错误（限速 / 5xx / 超时 / 连接失败）重试，403、404 这类确定性错误立即失败。
    失败时抛 FetchError，其消息已包含诊断与建议，可直接回填给模型。
    `_sleep` 可注入，便于测试零等待验证。
    """
    attempts = max(0, retries) + 1
    last_error: FetchError | None = None

    for attempt in range(attempts):
        resp: requests.Response | None = None
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            error = _diagnose_exception(exc, url)
        else:
            if resp.status_code < 400:
                resp.encoding = resp.apparent_encoding or "utf-8"
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()
                return soup
            error = _diagnose(resp, url)

        last_error = error
        is_last = attempt == attempts - 1
        if not error.retryable or is_last:
            break
        _sleep(_sleep_seconds(attempt, resp))

    assert last_error is not None
    if attempts > 1 and last_error.retryable:
        last_error.advice += f"（已自动重试 {attempts - 1} 次仍失败）"
        last_error.args = (f"[{last_error.kind}] {url} —— {last_error.detail}。建议：{last_error.advice}",)
    raise last_error


def fetch_url(url: str, timeout: int = 15, retries: int = DEFAULT_RETRIES) -> str:
    """抓取网页，去脚本样式后提取正文文本（截断到 6000 字符）。"""
    soup = _fetch_soup(url, timeout, retries)
    lines = [ln for ln in soup.get_text(separator="\n", strip=True).splitlines() if ln]
    text = "\n".join(lines)
    if len(text) > _TEXT_LIMIT:
        text = (
            text[:_TEXT_LIMIT]
            + f"\n\n（正文已截断：共 {len(text)} 字符，仅返回前 {_TEXT_LIMIT} 字符）"
        )
    return text


def _normalize(href: str, base: str) -> str | None:
    """把 href 解析成绝对 URL；跳过锚点、伪协议与非法链接，返回 None 表示丢弃。"""
    href = (href or "").strip()
    if not href or href.startswith("#"):
        return None
    if href.lower().startswith(("javascript:", "mailto:", "tel:", "data:")):
        return None
    absolute = urldefrag(urljoin(base, href))[0]  # 去掉 #fragment，避免同一页被重复计数
    if urlparse(absolute).scheme not in ("http", "https"):
        return None
    return absolute


def _iter_anchors(soup: BeautifulSoup) -> Iterator[tuple[str, str]]:
    """产出 (绝对 URL, 锚文本)。"""
    for a in soup.find_all("a", href=True):
        text = a.get_text(separator=" ", strip=True)
        yield a["href"], text


def extract_links(
    url: str,
    same_domain: bool = True,
    max_links: int = 50,
    timeout: int = 15,
    retries: int = DEFAULT_RETRIES,
) -> str:
    """抓取页面并抽取其中的链接，供后续翻页/深入抓取。"""
    soup = _fetch_soup(url, timeout, retries)
    base_domain = urlparse(url).netloc

    seen: set[str] = set()
    links: list[dict[str, str]] = []
    total = 0
    for href, text in _iter_anchors(soup):
        absolute = _normalize(href, url)
        if absolute is None:
            continue
        if same_domain and urlparse(absolute).netloc != base_domain:
            continue
        if absolute == urldefrag(url)[0]:  # 自引用链接
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        total += 1
        if len(links) < max_links:
            links.append({"text": text or "（无锚文本）", "url": absolute})

    result: dict[str, Any] = {
        "source": url,
        "total_links": total,
        "returned": len(links),
        "same_domain": same_domain,
        "links": links,
    }
    if total > len(links):
        result["truncated"] = f"共 {total} 条链接，仅返回前 {len(links)} 条；可提高 max_links 或设 same_domain=false"
    return json.dumps(result, ensure_ascii=False, indent=2)


fetch_tool = tool(
    name="fetch_url",
    description=(
        "抓取指定 URL 的网页内容，返回清洗后的正文文本。需要从网页获取信息时使用。"
        "遇到限速或服务端临时错误会自动重试；失败时会返回带原因与建议的错误说明。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "要抓取的网页地址，以 http/https 开头"},
            "timeout": {"type": "integer", "description": "单次请求超时秒数，默认 15"},
            "retries": {
                "type": "integer",
                "description": "可恢复错误（限速/5xx/超时）的最大重试次数，默认 2；设 0 不重试",
            },
        },
        "required": ["url"],
    },
)(fetch_url)


extract_links_tool = tool(
    name="extract_links",
    description=(
        "抓取指定 URL 的网页，返回页面中的链接列表（绝对 URL + 锚文本，JSON 格式）。"
        "需要翻页、找出下一步要访问的页面、或浏览站点目录时使用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "要分析链接的网页地址，以 http/https 开头"},
            "same_domain": {
                "type": "boolean",
                "description": "是否只保留与 url 同站点的链接，默认 true；需要跳到外部站点时设为 false",
            },
            "max_links": {
                "type": "integer",
                "description": "最多返回多少条链接，默认 50（结果里会给出 total_links 总数）",
            },
            "timeout": {"type": "integer", "description": "单次请求超时秒数，默认 15"},
            "retries": {
                "type": "integer",
                "description": "可恢复错误（限速/5xx/超时）的最大重试次数，默认 2；设 0 不重试",
            },
        },
        "required": ["url"],
    },
)(extract_links)
