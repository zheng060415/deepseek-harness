# deepseek-harness

一个极简、可读的大模型 **Agent 框架**，核心只有「思考 → 调用工具 → 观察结果 → 给出答案」一个循环，
内置搜索与网页抓取能力，可作为**爬虫 Agent** 的地基。

> 后端默认使用 **DeepSeek**（`deepseek-chat`，OpenAI 兼容接口），工具搜索走 **Tavily** API。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![CI](https://github.com/zheng060415/deepseek-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/zheng060415/deepseek-harness/actions)

---

## 特性

- **最小核心**：agent 循环只有几十行，一眼看懂，方便学习与扩展
- **三个内置工具**：`web_search`（搜索）、`fetch_url`（抓正文）、`extract_links`（抽链接）
- **会话管理**：消息历史、`fork`（派生会话）、`repair`（自愈消息序列）、`tool_history`、持久化
- **命令行入口**：`harness "任务"` 直接在终端运行
- **完整测试**：`pytest` 17 个用例覆盖核心逻辑，GitHub Actions CI 自动跑

## 架构

```
任务 → Agent.run()
        │
        ├─ 循环：请求 LLM → 解析 tool_calls → 执行工具 → 回填结果 → 继续
        │
        ├─ 工具：web_search / fetch_url / extract_links
        │
        └─ Session：消息历史 + 事件流（fork / repair / tool_history）
```

## 快速开始

```bash
# 1. 克隆并安装依赖
git clone https://github.com/zheng060415/deepseek-harness.git
cd deepseek-harness
pip install -r requirements.txt

# 2. 配置 API key
cp .env.example .env
# 编辑 .env，填入：
#   DEEPSEEK_API_KEY=sk-xxx        （DeepSeek 官方，platform.deepseek.com）
#   TAVILY_API_KEY=tvly-xxx        （搜索用，app.tavily.com，可选）

# 3. 运行
python examples/demo.py                          # 端到端 demo
python -m harness.cli "搜索并总结：什么是大模型 Agent"
python -m harness.cli --verbose "抓取 https://example.com 并概括"
```

安装为全局命令（可选）：

```bash
pip install -e .
harness "帮我搜索 xxx 并总结"
```

### 网页版聊天界面（零依赖）

除命令行外，还内置了一个网页聊天界面，浏览器打开即可像 ChatGPT 一样对话，实时显示 agent 的**思考过程**和**工具调用**：

```bash
python -m harness.webui
# 然后浏览器打开 http://127.0.0.1:7860
```

纯标准库实现（`http.server` + SSE），无需安装 Flask/FastAPI。

## 效果

`python -m harness.cli --verbose "抓取 https://example.com 并概括"` 的运行结果：

![运行效果](assets/core-demo-screenshot.png)

## 目录结构

```
deepseek-harness/
├── harness/
│   ├── cli.py              # 命令行入口
│   ├── webui.py            # 网页聊天界面（http.server + SSE）
│   ├── config.py           # 配置加载（.env / 环境变量）
│   └── core/
│       ├── agent.py        # Agent 门面：组装模块，暴露 run(task)
│       ├── agent_loop.py   # 主循环：思考 → 调工具 → 观察 → 答案
│       ├── llm.py          # LLM 客户端（DeepSeek）
│       ├── system_prompt.py# 系统提示词
│       ├── types.py        # Message / 事件类型
│       ├── session/        # 会话管理（fork / repair / tool_history）
│       └── tools/          # 工具层
│           ├── registry.py #   Tool / @tool / ToolRegistry
│           ├── search.py   #   web_search（Tavily）
│           ├── web.py      #   fetch_url + extract_links
│           └── image.py    #   generate_image（文生图，多模态）
├── examples/demo.py        # 端到端 demo
├── webui/index.html        # 网页聊天界面前端
├── tests/                  # pytest 测试
├── assets/                 # README 用到的截图
├── pyproject.toml          # 打包配置（entry point: harness）
└── requirements.txt
```

## 内置工具

| 工具 | 作用 | 关键参数 |
|---|---|---|
| `web_search` | 搜索网页，返回标题+链接+摘要（JSON） | `query` / `max_results` |
| `fetch_url` | 抓取单页正文（去脚本样式，超长截断） | `url` / `timeout` / `retries` |
| `extract_links` | 抽取页面链接（绝对化、去重、JSON） | `url` / `same_domain` / `max_links` |
| `generate_image` | 文生图（多模态输出），返回图片 URL | `prompt` / `size` / `n` |

> `generate_image` 是可选的多模态能力，接阿里百炼 DashScope（万相文生图）。
> 配置 `DASHSCOPE_API_KEY` 后自动启用；未配置则自动跳过，不影响其它工具。

搜索后端：`web_search` 采用 **Tavily → ddgs → Bing → Baidu** 四级自动降级——有 `TAVILY_API_KEY` 时优先走 Tavily（结构化结果、中文最好）；没有 key 时按查询语言把更匹配的后端提前（中文优先百度/ddgs、英文优先 Bing/ddgs），任一个后端返回结果即返回，全部失败才报错并给出逐后端诊断。可用环境变量 `HARNESS_SEARCH_BACKEND`（逗号分隔，如 `bing,baidu`）手动指定顺序。
`web_search` 找页面 → `fetch_url` / `extract_links` 深入，三者协作构成爬虫 Agent 的最小闭环。

## 如何扩展

在 `harness/core/tools/` 下用 `@tool(...)` 包装新函数，注册进 `tools/__init__.py` 的 `ALL_TOOLS` 即可。
Agent 循环会自动让模型感知新工具，**无需改动任何核心逻辑**。例如：

```python
@tool(name="extract_table", description="提取页面中的表格", parameters={...})
def extract_table(url: str) -> str:
    ...
```

## 运行测试

```bash
pip install pytest
pytest -v
```

## License

[MIT](LICENSE)
