#!/usr/bin/env python3
"""本机离线打包器：把 private/settings.json 转换为 GitHub Secrets 的值。

    python scripts/pack_job.py

输出到 private/（已 gitignore）：
    job_bundle.txt      -> GitHub Secret JOB_BUNDLE
    job_bundle_key.txt  -> GitHub Secret JOB_BUNDLE_KEY
    github_secrets.json -> 全部 GitHub Secrets（含 Google 服务账号凭据）

仅限本机运行，绝不提交 `private/` 或生成的密钥。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.crypto import decode_key, generate_key_b64, pack_json  # noqa: E402

BUNDLE_VERSION = 1
DEFAULT_SETTINGS = ROOT / "private" / "settings.json"


def _load_json_object(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return obj


def build_selection_query(
    folder_id: str | None,
    selection: dict[str, Any] | None = None,
) -> str:
    """根据 folderId 与 selection 选项生成 Drive v3 `q` 表达式。

    支持的 selection 键（在副本上处理，不修改入参）：
      - query：显式 q；含 `{FOLDER_ID}` 时替换为 folder_id
      - modifiedAfter：ISO 时间戳，追加 `modifiedTime > '<ts>'`
      - extraQuery：追加的额外条件，用 `and` 连接
    """
    options = dict(selection or {})
    explicit = options.pop("query", None)
    if folder_id and isinstance(explicit, str) and "{FOLDER_ID}" in explicit:
        return explicit.replace("{FOLDER_ID}", str(folder_id))
    if explicit:
        return explicit
    if not folder_id:
        return "trashed = false"
    clauses = [f"'{folder_id}' in parents", "trashed = false"]
    modified_after = options.pop("modifiedAfter", None)
    if modified_after:
        clauses.append(f"modifiedTime > '{modified_after}'")
    extra = options.pop("extraQuery", None)
    if extra:
        clauses.append(str(extra))
    return " and ".join(clauses)


def load_settings(path: Path, *, require_job: bool = True) -> dict[str, Any]:
    """读取统一的 private/settings.json，并解析其中引用的所有文件。"""
    settings = _load_json_object(path)
    private_dir = path.resolve().parent

    google = settings.get("google") or {}
    job_rel = settings.get("jobFile") or "job.py"
    job_path = Path(job_rel)
    if not job_path.is_absolute():
        job_path = private_dir / job_path
    if require_job and not job_path.is_file():
        raise FileNotFoundError(
            f"job file not found: {job_path} (copy private/job_template.py to private/job.py first)"
        )

    config = dict(settings.get("config") or {})
    selection = dict(config.get("selection") or {})
    folder_id = google.get("folderId")
    query = build_selection_query(folder_id, selection)
    for key in ("query", "modifiedAfter", "extraQuery"):
        selection.pop(key, None)
    selection["query"] = query
    if folder_id:
        selection["folderId"] = folder_id
    config["selection"] = selection

    actors = [str(a).strip() for a in (settings.get("allowedActors") or []) if str(a).strip()]
    if "github-actions[bot]" not in actors:
        actors.append("github-actions[bot]")

    sa_file = google.get("serviceAccountFile")
    if not sa_file:
        raise ValueError("settings.google.serviceAccountFile is required")
    sa_path = Path(str(sa_file))
    if not sa_path.is_absolute():
        sa_path = private_dir / sa_path
    sa_text = sa_path.read_text(encoding="utf-8").strip()
    sa_obj = json.loads(sa_text)
    if sa_obj.get("type") != "service_account" or not sa_obj.get("client_email"):
        raise ValueError(f"invalid service account JSON: {sa_path}")

    return {
        "job_path": job_path,
        "config": config,
        "secrets": dict(settings.get("secrets") or {}),
        "allowed_actors": actors,
        "google_secrets": {"GOOGLE_SERVICE_ACCOUNT_JSON": sa_text},
        "private_dir": private_dir,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--settings",
        type=Path,
        default=DEFAULT_SETTINGS,
        help=f"private settings file (default: {DEFAULT_SETTINGS})",
    )
    parser.add_argument("--key", help="existing base64 key (omit to generate a new one)")
    parser.add_argument("--out", type=Path, help="write JOB_BUNDLE here instead of default path")
    parser.add_argument("--key-out", type=Path, help="write JOB_BUNDLE_KEY here")
    args = parser.parse_args()

    if not args.settings.is_file():
        raise FileNotFoundError(
            f"settings file not found: {args.settings} "
            "(create private/settings.json from private/settings.example.json)"
        )
    loaded = load_settings(args.settings)
    job_source = loaded["job_path"].read_text(encoding="utf-8")
    compile(job_source, "<job>", "exec")  # 提前暴露语法错误
    if "def run(ctx" not in job_source:
        raise ValueError("job source must define `def run(ctx): ...`")

    key_b64 = args.key or generate_key_b64()
    bundle = {
        "version": BUNDLE_VERSION,
        "allowedActors": loaded["allowed_actors"],
        "config": loaded["config"],
        "secrets": loaded["secrets"],
        "jobSource": job_source,
    }
    token = pack_json(bundle, decode_key(key_b64))
    private_dir = loaded["private_dir"]
    bundle_path = args.out or private_dir / "job_bundle.txt"
    key_path = args.key_out or private_dir / "job_bundle_key.txt"
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    # 不写末尾换行：避免复制到 GitHub Secrets 时带入不可见空白
    bundle_path.write_text(token, encoding="utf-8", newline="")
    key_path.write_text(key_b64, encoding="utf-8", newline="")
    all_secrets = {**loaded["google_secrets"], "JOB_BUNDLE": token, "JOB_BUNDLE_KEY": key_b64}
    secrets_path = private_dir / "github_secrets.json"
    secrets_path.write_text(
        json.dumps(all_secrets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote JOB_BUNDLE ({len(token)} chars) -> {bundle_path}")
    print(f"Wrote JOB_BUNDLE_KEY -> {key_path}")
    print(f"Wrote ALL GitHub Secrets -> {secrets_path}")
    print("Copy github_secrets.json key/values into GitHub Settings -> Secrets -> Actions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
