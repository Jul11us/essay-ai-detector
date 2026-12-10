"""拒绝别的网站借浏览器向本机接口提交请求。

本站只监听 127.0.0.1，但用户浏览器里打开的任何网页都能向 `http://127.0.0.1:8000`
发 POST：表单和 multipart 上传属于 CORS 的「简单请求」，浏览器不先做预检，请求照样
送到后端，只是对方读不到响应。结果就是任意网页都能让这台电脑跑模型推理、占住唯一的
推理闸门。DNS 重绑定（恶意域名解析到 127.0.0.1）还能让对方以「同源」身份读到响应。

浏览器发写请求时一定会带 `Origin`。这里只放行来自本机的页面（127.0.0.1、localhost、
::1，任意端口，覆盖 Vite 开发服务器和后端自带的前端），以及 `DETECTOR_ALLOWED_ORIGINS`
里显式列出的来源。不带 `Origin` 的请求（benchmark.py、curl、测试客户端）不受影响：
它们不是浏览器，也就不存在被别的网页冒用的问题。
"""

from __future__ import annotations

import json
import os
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
MESSAGE = "请求来自其他网站，已拒绝。请直接在本机打开本站页面使用。"


def _extra_origins() -> frozenset[str]:
    raw = os.environ.get("DETECTOR_ALLOWED_ORIGINS", "")
    return frozenset(item.strip().rstrip("/") for item in raw.split(",") if item.strip())


def origin_allowed(origin: str, extra: frozenset[str] = frozenset()) -> bool:
    if origin.rstrip("/") in extra:
        return True
    try:
        parts = urlsplit(origin)
        host = parts.hostname
        _ = parts.port  # a malformed port raises ValueError
    except ValueError:
        return False
    # "null"（沙箱 iframe、file://）没有 scheme，也就没有 hostname，一律拒绝。
    return parts.scheme in ("http", "https") and host in LOOPBACK_HOSTS


class OriginGuardMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.extra = _extra_origins()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            origin = Headers(scope=scope).get("origin")
            if origin is not None and not origin_allowed(origin, self.extra):
                body = json.dumps(
                    {"error": "forbidden_origin", "message": MESSAGE}, ensure_ascii=False
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
