"""通用 HTTP 中转客户端的单元测试。"""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from src.relay_client import RelayClient, RelayError

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeRelay(BaseHTTPRequestHandler):
    calls = []
    fail_errcode = 0

    def log_message(self, *args):
        pass

    def _reply(self, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self, method):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        parsed = urlparse(self.path)
        FakeRelay.calls.append((method, parsed.path, parse_qs(parsed.query), raw))
        if FakeRelay.fail_errcode:
            self._reply({"errcode": FakeRelay.fail_errcode, "errmsg": "denied"})
            return
        if parsed.path.endswith("/token"):
            self._reply({"access_token": "TOKEN_TEST", "expires_in": 7200})
        elif parsed.path.endswith("/image"):
            self._reply({"url": "https://cdn.example.com/img/0"})
        elif parsed.path.endswith("/cover"):
            self._reply({"media_id": "COVER_MEDIA_ID"})
        elif parsed.path.endswith("/item"):
            self._reply({"media_id": "ITEM_MEDIA_ID"})
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_POST(self):  # noqa: N802
        self._handle("POST")


@pytest.fixture
def relay():
    FakeRelay.calls = []
    FakeRelay.fail_errcode = 0
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), FakeRelay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}", "RELAY_ID_1"
    server.shutdown()
    server.server_close()


def test_relay_path_and_call_chain(relay):
    base, relay_id = relay
    client = RelayClient(base, relay_id, prefix="/relay")
    assert client.url("/token") == f"{base}/relay/{relay_id}/token"

    token = client.call(
        "GET", "/token", params={"appid": "ID1", "secret": "SECRET1"}
    )["access_token"]
    cover = client.post_file(
        "/cover", "cover.png", PNG, "image/png", access_token=token, type="image"
    )
    cdn = client.post_file("/image", "body.png", PNG, "image/png", access_token=token)
    item = client.post_json(
        "/item",
        {"articles": [{"title": "T", "content": cdn["url"]}]},
        access_token=token,
    )

    assert token == "TOKEN_TEST"
    assert cover["media_id"] == "COVER_MEDIA_ID"
    assert cdn["url"] == "https://cdn.example.com/img/0"
    assert item["media_id"] == "ITEM_MEDIA_ID"

    assert all(c[1].startswith(f"/relay/{relay_id}/") for c in FakeRelay.calls)
    assert all("/api/" not in c[1] for c in FakeRelay.calls)
    assert FakeRelay.calls[0][2]["secret"] == ["SECRET1"]
    assert FakeRelay.calls[1][2]["type"] == ["image"]
    assert FakeRelay.calls[1][2]["access_token"] == ["TOKEN_TEST"]
    assert PNG in FakeRelay.calls[1][3]


def test_errcode_fails_without_leaking_secret(relay):
    base, relay_id = relay
    FakeRelay.fail_errcode = 401  # 中转鉴权失败同样返回 HTTP 200
    client = RelayClient(base, relay_id)
    with pytest.raises(RelayError) as exc:
        client.call("GET", "/token", params={"secret": "SUPER_SECRET_VALUE"})
    assert exc.value.errcode == 401
    assert "SUPER_SECRET_VALUE" not in str(exc.value)
