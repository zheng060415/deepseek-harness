"""webui.py —— 为 deepseek-harness 提供一个极简网页聊天界面。

零第三方依赖：只用标准库 http.server + json 实现。

启动方式（在项目根目录）：
    python -m harness.webui

然后浏览器打开 http://127.0.0.1:7860 即可聊天。

设计要点：
- GET  /           → 返回 webui/index.html
- GET  /events     → SSE 长连接，实时推送 agent 的思考过程 / 工具调用 / 最终答案
- POST /chat       → 提交新任务，触发一轮 agent 循环
- 事件复用 agent 的 on_event 回调，前端据此渲染「工具调用卡片」和「答案气泡」
"""
from __future__ import annotations

import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import load_config
from .core import Agent
from .core.tools import ToolRegistry, collect_tools

HOST = "127.0.0.1"
PORT = 7860
INDEX_FILE = Path(__file__).resolve().parent.parent / "webui" / "index.html"

# 每个 SSE 客户端一个队列，推送事件
_subscribers: list[queue.Queue] = []
_lock = threading.Lock()


def _publish(event: dict) -> None:
    """把一条事件广播给所有已连接的 SSE 客户端。"""
    with _lock:
        subs = list(_subscribers)
    for q in subs:
        q.put(event)


def _build_agent() -> Agent:
    config = load_config()
    registry = ToolRegistry()
    # load_config() 之后动态收集工具，确保 generate_image 按 DASHSCOPE_API_KEY 正确启用
    for t in collect_tools():
        registry.register(t)

    def on_event(ev: dict) -> None:
        _publish(ev)

    return Agent(config=config, registry=registry, on_event=on_event)


class Handler(BaseHTTPRequestHandler):
    server_version = "deepseek-harness-webui"
    agent: Agent | None = None

    def log_message(self, fmt: str, *args) -> None:  # 静默日志，避免刷屏
        pass

    def _send_json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            if not INDEX_FILE.exists():
                self._send_json({"error": "webui/index.html 不存在"}, 404)
                return
            body = INDEX_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/events":
            # SSE 长连接
            q: queue.Queue = queue.Queue()
            with _lock:
                _subscribers.append(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                while True:
                    try:
                        ev = q.get(timeout=15)
                    except queue.Empty:
                        # 心跳，保持连接
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    data = json.dumps(ev, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                with _lock:
                    if q in _subscribers:
                        _subscribers.remove(q)
            return

        self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/chat":
            self._send_json({"error": "not found"}, 404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"error": "请求体不是合法 JSON"}, 400)
            return

        task = (payload.get("task") or "").strip()
        if not task:
            self._send_json({"error": "task 不能为空"}, 400)
            return

        agent = self.agent or _build_agent()
        self.agent = agent

        _publish({"type": "user", "payload": {"content": task}})
        _publish({"type": "status", "payload": {"state": "thinking"}})

        def _run() -> None:
            try:
                answer, _ = agent.run(task)
            except Exception as exc:  # noqa: BLE001
                _publish({"type": "error", "payload": {"content": str(exc)}})
                _publish({"type": "status", "payload": {"state": "idle"}})
                return
            _publish({"type": "final", "payload": {"content": answer}})
            _publish({"type": "status", "payload": {"state": "idle"}})

        threading.Thread(target=_run, daemon=True).start()
        self._send_json({"ok": True})


def main() -> int:
    config = load_config()
    if not config.api_key:
        print("错误：未找到 DEEPSEEK_API_KEY，请先在项目根目录 .env 中配置。")
        return 1
    if not INDEX_FILE.exists():
        print(f"错误：找不到 {INDEX_FILE}")
        return 1

    Handler.agent = _build_agent()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"deepseek-harness 网页版已启动：http://{HOST}:{PORT}")
    print("按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
