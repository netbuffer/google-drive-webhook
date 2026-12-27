import json
from pathlib import Path

from src import bootstrap
from src.crypto import decode_key, generate_key_b64, pack_json


class FakeReader:
    def __init__(self):
        self.calls = []

    def iter_files(self, query, page_size=100):
        self.calls.append(("list", query))
        return [{"id": "f1", "name": "report.csv"}]

    def download_bytes(self, file_id):
        self.calls.append(("download", file_id))
        return b"a,b\n1,2\n"


def _make_env(monkeypatch, bundle, key_b64, actor="github-actions[bot]"):
    monkeypatch.setenv("JOB_BUNDLE", pack_json(bundle, decode_key(key_b64)))
    monkeypatch.setenv("JOB_BUNDLE_KEY", key_b64)
    monkeypatch.setenv("GITHUB_ACTOR", actor)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def _bundle(source, actors=None, config=None):
    return {
        "version": 1,
        "allowedActors": actors or ["github-actions[bot]", "alice"],
        "config": config or {"selection": {"query": "trashed = false"}},
        "secrets": {"DELIVERY_HMAC_SECRET": "topsecret"},
        "jobSource": source,
    }


def test_missing_secrets_returns_2(monkeypatch):
    monkeypatch.delenv("JOB_BUNDLE", raising=False)
    monkeypatch.delenv("JOB_BUNDLE_KEY", raising=False)
    assert bootstrap.main() == 2


def test_unauthorized_actor_returns_2(monkeypatch):
    key = generate_key_b64()
    _make_env(monkeypatch, _bundle("def run(ctx):\n    pass\n"), key, actor="mallory")
    assert bootstrap.main() == 2


def test_repository_owner_can_trigger_manually(monkeypatch):
    key = generate_key_b64()
    monkeypatch.setattr(bootstrap.DriveReader, "from_env", staticmethod(lambda: FakeReader()))
    _make_env(monkeypatch, _bundle("def run(ctx):\n    pass\n"), key, actor="repo-owner")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", "repo-owner")
    assert bootstrap.main() == 0


def test_wrong_key_returns_2(monkeypatch):
    key = generate_key_b64()
    _make_env(monkeypatch, _bundle("def run(ctx):\n    pass\n"), key)
    monkeypatch.setenv("JOB_BUNDLE_KEY", generate_key_b64())
    assert bootstrap.main() == 2


def test_private_job_receives_reader_and_secrets(monkeypatch, tmp_path: Path):
    key = generate_key_b64()
    reader = FakeReader()
    out = tmp_path / "result.json"
    monkeypatch.setattr(bootstrap.DriveReader, "from_env", staticmethod(lambda: reader))
    source = (
        "import json, pathlib\n"
        "def run(ctx):\n"
        "    files = list(ctx.reader.iter_files(ctx.config['selection']['query']))\n"
        "    data = ctx.reader.download_bytes(files[0]['id'])\n"
        "    secret = ctx.require_secret('DELIVERY_HMAC_SECRET')\n"
        "    pathlib.Path(ctx.config['out']).write_text(json.dumps({\n"
        "        'name': files[0]['name'], 'data': data.decode(),\n"
        "        'event': ctx.meta['event_name'], 'secret_len': len(secret)}))\n"
    )
    _make_env(
        monkeypatch,
        _bundle(source, config={"selection": {"query": "trashed = false"}, "out": str(out)}),
        key,
    )
    assert bootstrap.main() == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {
        "name": "report.csv",
        "data": "a,b\n1,2\n",
        "event": "schedule",
        "secret_len": len("topsecret"),
    }
    assert reader.calls == [("list", "trashed = false"), ("download", "f1")]


def test_job_missing_run_returns_2(monkeypatch):
    key = generate_key_b64()
    reader = FakeReader()
    monkeypatch.setattr(bootstrap.DriveReader, "from_env", staticmethod(lambda: reader))
    _make_env(monkeypatch, _bundle("VALUE = 1\n"), key)
    assert bootstrap.main() == 2


def test_nested_secret_strings_are_masked(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    bootstrap._register_masks(
        {
            "DELIVERY_HMAC_SECRET": "SECRET_001",
            "NESTED_MAP": {"A": {"key": "NESTED_SECRET_VALUE"}},
        }
    )
    captured = capsys.readouterr().out
    assert "::add-mask::SECRET_001" in captured
    assert "::add-mask::NESTED_SECRET_VALUE" in captured
