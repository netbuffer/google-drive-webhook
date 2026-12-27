"""通用钉钉自定义群机器人通知客户端。

支持 Webhook 地址与可选的「加签」安全校验：
    POST https://oapi.dingtalk.com/robot/send?access_token=...&timestamp=...&sign=...
    {"msgtype": "markdown", "markdown": {"title": "...", "text": "..."},
     "msgUuid": "..."}

本模块只负责传输协议，不含任何群地址、关键字或业务内容；
这些全部放在加密的 job bundle 中。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
import urllib.parse
from typing import Any

import requests

from .errors import BridgeError

DEFAULT_TIMEOUT = 15


def _sign(secret: str, timestamp: str) -> str:
    """按钉钉加签规范计算签名：base64(HMAC-SHA256(secret, "{timestamp}\\n{secret}"))。"""
    text = f"{timestamp}\n{secret}".encode()
    digest = hmac.new(secret.encode("utf-8"), text, hashlib.sha256).digest()
    return urllib.parse.quote_plus(base64.b64encode(digest).decode("ascii"))


class DingTalkNotifier:
    """向钉钉自定义群机器人发送 Markdown 通知。"""

    def __init__(
        self,
        webhook_url: str,
        *,
        secret: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
    ) -> None:
        if not webhook_url:
            raise BridgeError("DingTalk webhook_url is required")
        self.webhook_url = webhook_url
        self.secret = secret
        self.timeout = timeout
        self.session = session or requests.Session()

    def send_markdown(self, title: str, text: str, msg_uuid: str | None = None) -> dict[str, Any]:
        """发送 Markdown 消息；返回钉钉响应，失败时抛 BridgeError。"""
        url = self.webhook_url
        if self.secret:
            timestamp = str(int(time.time() * 1000))
            url += f"&timestamp={timestamp}&sign={_sign(self.secret, timestamp)}"
        payload: dict[str, Any] = {
            "msgtype": "markdown",
            "markdown": {"title": title, "text": text},
            "msgUuid": msg_uuid or secrets.token_hex(12),
        }
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
        except requests.RequestException as exc:
            # 绝不打印 URL：其中含 access_token。
            raise BridgeError(f"DingTalk transport error ({type(exc).__name__})") from None
        if response.status_code >= 400:
            raise BridgeError(f"DingTalk HTTP {response.status_code}")
        response.encoding = "utf-8"
        try:
            data = response.json()
        except ValueError:
            raise BridgeError("DingTalk returned invalid JSON") from None
        if not isinstance(data, dict) or data.get("errcode") != 0:
            code = data.get("errcode") if isinstance(data, dict) else None
            raise BridgeError(f"DingTalk rejected message (errcode={code})")
        return data
