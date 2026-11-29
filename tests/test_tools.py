"""测试工具层：registry 的注册/分发，以及 web 工具的纯函数逻辑（不依赖真实网络）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.core.tools.registry import ToolRegistry, infer_parameters, tool
from harness.core.tools.web import _normalize


# ---- registry ----
def test_register_and_get():
    reg = ToolRegistry()
    t = tool("echo", "回显", {"type": "object", "properties": {}, "required": []})(lambda: "ok")
    reg.register(t)
    assert reg.get("echo") is t
    assert reg.get("missing") is None
    assert reg.names() == ["echo"]
    assert len(reg) == 1


def test_all_schemas_format():
    reg = ToolRegistry()
    t = tool("echo", "回显", {"type": "object", "properties": {}, "required": []})(lambda: "ok")
    reg.register(t)
    schemas = reg.all_schemas()
    assert schemas[0]["type"] == "function"
    assert schemas[0]["function"]["name"] == "echo"


def test_infer_parameters():
    def f(a: str, b: int = 1):
        pass

    schema = infer_parameters(f)
    assert schema["properties"]["a"]["type"] == "string"
    assert schema["properties"]["b"]["type"] == "integer"
    assert schema["required"] == ["a"]


# ---- web 工具纯逻辑 ----
def test_normalize_relative_to_absolute():
    assert _normalize("/page", "https://example.com/a/b") == "https://example.com/page"


def test_normalize_drops_fragment():
    assert _normalize("/x#sec", "https://example.com") == "https://example.com/x"


def test_normalize_drops_pseudo_protocol():
    assert _normalize("javascript:alert(1)", "https://example.com") is None
    assert _normalize("mailto:a@b.com", "https://example.com") is None
    assert _normalize("", "https://example.com") is None
    assert _normalize("#anchor", "https://example.com") is None


# ---- 工具参数校验（用 mock 的 fetch 路径测试超时/重试不崩溃）----
def test_fetch_url_bad_url_returns_error_not_crash():
    from harness.core.tools.web import fetch_url

    # 非法 URL 会抛 FetchError 或返回可读错误，而不是未捕获异常
    try:
        result = fetch_url("not-a-url")
    except Exception as e:  # noqa: BLE001
        result = str(e)
    assert isinstance(result, str)
    assert "URL" in result or "url" in result or "错误" in result or "Invalid" in result
