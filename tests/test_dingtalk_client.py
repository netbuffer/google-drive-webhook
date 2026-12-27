"""钉钉群机器人通知客户端的单元测试。"""

import base64
import hashlib
import hmac
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from src.dingtalk_client import DingTalkNotifier, _sign
from src.errors import BridgeError

CALLS: list[tuple[dict, dict]] = []
FAIL = False


class FakeDingTalk(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        parsed = urlparse(self.path)
        CALLS.append((parse_qs(parsed.query), json.loads(raw.decode("utf-8"))))
        body = json.dumps(
            {"errcode": 1 if FAIL else 0, "errmsg": "denied" if FAIL else "ok"}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    global FAIL
    CALLS.clear()
    FAIL = False
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    httpd = ThreadingHTTPServer(("127.0.0.1", port), FakeDingTalk)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/robot/send?access_token=TEST_TOKEN"
    httpd.shutdown()
    httpd.server_close()


def test_send_markdown_with_sign(server):
    secret = "SEC123"
    ts = "1700000000000"
    expected = hmac.new(
        secret.encode(), f"{ts}\n{secret}".encode(), hashlib.sha256
    ).digest()
    assert _sign(secret, ts) == base64.b64encode(expected).decode().replace("+", "%2B").replace(
        "/", "%2F"
    ).replace("=", "%3D")

    client = DingTalkNotifier(server, secret=secret)
    client.send_markdown("标题", "正文 ![](https://img.example.com/a.jpg)", msg_uuid="uuid-1")
    query, payload = CALLS[0]
    assert query["access_token"] == ["TEST_TOKEN"]
    assert "timestamp" in query and "sign" in query
    assert payload["msgtype"] == "markdown"
    assert payload["markdown"]["title"] == "标题"
    assert "img.example.com" in payload["markdown"]["text"]
    assert payload["msgUuid"] == "uuid-1"


def test_rejected_message_raises_without_leaking_url(server):
    global FAIL
    FAIL = True
    client = DingTalkNotifier(server)
    with pytest.raises(BridgeError) as exc:
        client.send_markdown("标题", "正文")
    assert "TEST_TOKEN" not in str(exc.value)
    assert "errcode=1" in str(exc.value)
