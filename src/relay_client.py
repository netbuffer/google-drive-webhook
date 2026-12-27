"""通用 HTTP 中转客户端：经固定出口中转服务调用远端接口。

本模块刻意开源，只包含传输协议；不含中转标识、凭据、远端路径与业务规则，
这些全部放在加密的 job bundle（GitHub Secrets）中。

URL 格式：
    <base_url><prefix>/<relay_id>/<remote_path>?<query>

中转服务高保真转发 method / query / headers / body 到上游接口。
中转鉴权失败与上游业务错误都可能以 HTTP 200 + 非零 `errcode` 返回，
因此每次响应都会统一校验 `errcode`。
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

import requests

from .errors import BridgeError


class RelayError(BridgeError):
    """中转服务或上游接口返回了非零 errcode。"""

    def __init__(self, errcode: int | str, errmsg: str = "") -> None:
        self.errcode = errcode
        self.errmsg = errmsg
        super().__init__(f"relay error {errcode}: {errmsg}")


class RelayClient:
    """通过白名单中转服务调用任意远端接口。"""

    def __init__(
        self,
        base_url: str,
        relay_id: str,
        *,
        prefix: str = "",
        timeout: int = 30,
        session: requests.Session | None = None,
    ) -> None:
        if not base_url or not relay_id:
            raise BridgeError("base_url and relay_id are required")
        self.base_url = base_url.rstrip("/")
        self.relay_id = relay_id
        self.prefix = "/" + prefix.strip("/") if prefix.strip("/") else ""
        self.timeout = timeout
        self.session = session or requests.Session()

    def url(self, remote_path: str, **params: Any) -> str:
        """拼接 <base_url><prefix>/<relay_id><remote_path>?params。"""
        path = "/" + remote_path.lstrip("/")
        url = f"{self.base_url}{self.prefix}/{self.relay_id}{path}"
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += "?" + urlencode(clean)
        return url

    def call(self, method: str, remote_path: str, **kwargs: Any) -> dict[str, Any]:
        """透传原始请求并校验返回体中的 errcode。"""
        url = self.url(remote_path, **kwargs.pop("params", {}))
        kwargs.setdefault("timeout", self.timeout)
        try:
            response = self.session.request(method, url, **kwargs)
        except requests.RequestException as exc:
            # 绝不记录 URL：query 中可能携带 token 或其他敏感参数。
            raise BridgeError(f"relay transport error ({type(exc).__name__})") from None
        if response.status_code >= 400:
            raise BridgeError(f"relay HTTP {response.status_code}")
        # 上游 JSON 实际是 UTF-8，哪怕响应头是 text/plain 且未声明 charset
        # （否则 requests 会把 text/* 按 ISO-8859-1 解码，导致中文乱码）。
        response.encoding = "utf-8"
        try:
            data = response.json()
        except ValueError:
            raise BridgeError("relay returned invalid JSON") from None
        if not isinstance(data, dict):
            raise BridgeError("relay returned unexpected JSON shape")
        errcode = data.get("errcode", 0)
        if errcode not in (0, "0", None):
            raise RelayError(errcode, str(data.get("errmsg", "")))
        return data

    def post_json(self, remote_path: str, body: dict[str, Any], **params: Any) -> dict[str, Any]:
        """以 UTF-8 编码的 JSON POST 透传请求。"""
        return self.call(
            "POST",
            remote_path,
            params=params,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )

    def post_file(
        self,
        remote_path: str,
        filename: str,
        raw: bytes,
        content_type: str = "application/octet-stream",
        field: str = "media",
        **params: Any,
    ) -> dict[str, Any]:
        """以 multipart/form-data 透传文件上传。"""
        return self.call(
            "POST",
            remote_path,
            params=params,
            files={field: (filename, raw, content_type)},
        )
