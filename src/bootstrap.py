"""GitHub Actions Runner 的入口。

仅从环境变量读取两个 Secrets（JOB_BUNDLE、JOB_BUNDLE_KEY），
在内存中解密私有 job、校验触发者身份并执行。

解密后的源码绝不落盘、绝不打印、绝不作为 workflow artifact 上传；
公开仓库中只可见通用的 DriveReader 等能力。
"""

from __future__ import annotations

import logging
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any

from .crypto import decode_key, unpack_json
from .drive_reader import DriveReader
from .errors import AccessDeniedError, BridgeError, BundleError, ConfigurationError

LOGGER = logging.getLogger("gdw.bootstrap")

BUNDLE_VERSION = 1


@dataclass
class JobContext:
    """交给私有 job 的显式能力边界。"""

    reader: DriveReader
    config: dict[str, Any]
    secrets: dict[str, Any]
    meta: dict[str, str] = field(default_factory=dict)
    logger: logging.Logger = LOGGER

    def require_secret(self, name: str) -> str:
        value = self.secrets.get(name)
        if not isinstance(value, str) or not value:
            raise ConfigurationError(f"private bundle is missing secret {name!r}")
        return value

    def require_secret_map(self, name: str) -> dict[str, Any]:
        value = self.secrets.get(name)
        if not isinstance(value, dict) or not value:
            raise ConfigurationError(f"private bundle is missing secret map {name!r}")
        return value


def _collect_secret_strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj] if len(obj) >= 6 else []
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _collect_secret_strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _collect_secret_strings(v)]
    return []


def _register_masks(secrets_map: dict[str, Any]) -> None:
    """通知 GitHub Actions 对敏感值脱敏，包括嵌套字典中的字符串。"""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for value in _collect_secret_strings(secrets_map):
        print(f"::add-mask::{value}", flush=True)


def _load_bundle() -> dict[str, Any]:
    token = os.environ.get("JOB_BUNDLE")
    key_b64 = os.environ.get("JOB_BUNDLE_KEY")
    if not token or not key_b64:
        raise ConfigurationError(
            "JOB_BUNDLE and JOB_BUNDLE_KEY must be set as GitHub Actions secrets"
        )
    bundle = unpack_json(token, decode_key(key_b64))
    if bundle.get("version") != BUNDLE_VERSION:
        raise BundleError(f"unsupported bundle version: {bundle.get('version')!r}")
    if not isinstance(bundle.get("jobSource"), str) or not bundle["jobSource"].strip():
        raise BundleError("bundle does not contain jobSource")
    for key in ("config", "secrets"):
        if not isinstance(bundle.get(key), dict):
            raise BundleError(f"bundle.{key} must be an object")
    return bundle


def _check_actor(bundle: dict[str, Any]) -> None:
    """防止公开仓库被无关人员触发。

    GitHub 在手动 `workflow_dispatch` 时把 GITHUB_ACTOR 设为点击运行的用户，
    在定时 `schedule` 时设为 `github-actions[bot]`。
    仓库所有者（`GITHUB_REPOSITORY_OWNER`）默认放行，
    因此无需把个人 GitHub 用户名写进加密包。
    """
    allowed = bundle.get("allowedActors")
    if not isinstance(allowed, list) or not allowed:
        raise BundleError("bundle.allowedActors must be a non-empty list")
    actor = os.environ.get("GITHUB_ACTOR", "local")
    event = os.environ.get("GITHUB_EVENT_NAME", "local")
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    # 定时任务固定以 github-actions[bot] 身份运行。
    if actor == "github-actions[bot]" or (owner and actor == owner) or actor in allowed:
        LOGGER.info("Trigger authorized (event=%s)", event)
        return
    raise AccessDeniedError(f"actor {actor!r} is not authorized (event={event})")


def _execute_job(bundle: dict[str, Any]) -> None:
    ctx = JobContext(
        reader=DriveReader.from_env(),
        config=bundle["config"],
        secrets=bundle["secrets"],
        meta={
            "repository": os.environ.get("GITHUB_REPOSITORY", "local"),
            "server_url": os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
            "run_id": os.environ.get("GITHUB_RUN_ID", "local"),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
            "event_name": os.environ.get("GITHUB_EVENT_NAME", "local"),
            "trigger_source": os.environ.get("TRIGGER_SOURCE", ""),
            "actor": os.environ.get("GITHUB_ACTOR", "local"),
            "runner_name": os.environ.get("RUNNER_NAME", "local"),
            "runner_os": os.environ.get("RUNNER_OS", "local"),
            "egress_ip": os.environ.get("RUNNER_EGRESS_IP", "unknown"),
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    )
    namespace: dict[str, Any] = {
        "__name__": "gdw_private_job",
        "__builtins__": __builtins__,
        "JobContext": JobContext,
        "DriveReader": DriveReader,
    }
    code = compile(bundle["jobSource"], "<encrypted-job>", "exec")
    exec(code, namespace)  # noqa: S102 - 刻意只在内存中执行已认证的 bundle
    run = namespace.get("run")
    if not callable(run):
        raise BundleError("encrypted jobSource must define a callable run(ctx)")
    run(ctx)


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("GDW_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    try:
        bundle = _load_bundle()
        _check_actor(bundle)
        _register_masks(bundle["secrets"])
        _execute_job(bundle)
    except ConfigurationError as exc:
        LOGGER.error("Configuration error: %s", exc)
        return 2
    except BridgeError as exc:
        LOGGER.error("Bridge error: %s", exc)
        return 1
    except Exception as exc:  # noqa: BLE001 - 不打印 HTTP 客户端的原始异常文本，防止泄露 URL
        LOGGER.error("Job execution failed (%s); check private job logs", type(exc).__name__)
        return 1
    LOGGER.info("Bridge run finished successfully")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
