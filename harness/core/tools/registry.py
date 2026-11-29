"""core/tools/ —— 工具定义与注册表。

对齐老师示例中 tools/ 目录的角色。
"""
from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    func: Callable[..., Any] = field(repr=False)

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def run(self, **kwargs: Any) -> Any:
        return self.func(**kwargs)


def tool(name: str, description: str, parameters: dict[str, Any]):
    """装饰器：把普通函数包装成 Tool。"""

    def decorator(func: Callable[..., Any]) -> Tool:
        return Tool(name=name, description=description, parameters=parameters, func=func)

    return decorator


def infer_parameters(func: Callable[..., Any]) -> dict[str, Any]:
    """从函数签名自动推导 json schema（基础类型）。"""
    sig = inspect.signature(func)
    props: dict[str, Any] = {}
    required: list[str] = []
    type_map = {str: "string", int: "integer", float: "number", bool: "boolean"}
    for pname, param in sig.parameters.items():
        if param.default is inspect.Parameter.empty:
            required.append(pname)
        props[pname] = {"type": type_map.get(param.annotation, "string")}
    return {"type": "object", "properties": props, "required": required}


class ToolRegistry:
    """工具注册表：按名字索引所有可用工具。"""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, t: Tool) -> None:
        self._tools[t.name] = t

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all_schemas(self) -> list[dict[str, Any]]:
        return [t.to_openai_schema() for t in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def __len__(self) -> int:
        return len(self._tools)
