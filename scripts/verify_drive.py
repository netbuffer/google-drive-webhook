#!/usr/bin/env python3
"""用统一的 private/settings.json 只读验证 Google Drive 访问。

    python scripts/verify_drive.py                 # 列出配置目录下的文件
    python scripts/verify_drive.py --download-all  # 同时逐个读取字节/文本

只读操作：只打印元数据与字节数/字符数，不向任何位置写入凭据。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pack_job import DEFAULT_SETTINGS, load_settings  # noqa: E402

from src.drive_reader import DriveReader  # noqa: E402
from src.errors import DriveError  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument("--download-all", action="store_true")
    args = parser.parse_args()

    loaded = load_settings(args.settings, require_job=False)
    reader = DriveReader(
        service_account_json=loaded["google_secrets"]["GOOGLE_SERVICE_ACCOUNT_JSON"],
    )
    query = loaded["config"]["selection"]["query"]
    files = list(reader.iter_files(query))
    print(f"Query: {query}")
    print(f"Matched files: {len(files)}")
    for item in files:
        line = f"  {item.get('id')} | {item.get('name')} | {item.get('mimeType')}"
        if args.download_all:
            try:
                mime = str(item.get("mimeType") or "")
                if mime.startswith("application/vnd.google-apps."):
                    text = reader.download_text(item["id"])
                    line += f" | text chars={len(text)}"
                else:
                    raw = reader.download_bytes(item["id"])
                    line += f" | bytes={len(raw)}"
            except (DriveError, UnicodeDecodeError) as exc:
                line += f" | DOWNLOAD FAILED: {type(exc).__name__}"
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
