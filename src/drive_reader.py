"""通用的 Google Drive v3 只读客户端。

这是整个桥接程序中唯一与 Google 通信的模块，刻意开源：
不含任何文件夹 ID、文件筛选规则、业务逻辑或凭据。
认证使用 Google 服务账号（drive.readonly 只读权限），
目标 Drive 文件夹需以「查看者」身份共享给该服务账号。
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from .errors import ConfigurationError, DriveError

LOGGER = logging.getLogger("gdw.drive")

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
DEFAULT_FIELDS = (
    "nextPageToken,files(id,name,mimeType,size,modifiedTime,createdTime,"
    "md5Checksum,sha256Checksum,parents,trashed)"
)
DEFAULT_MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024  # 单文件下载上限 256 MiB


class DriveReader:
    """Drive v3 轻量封装：支持分页、下载大小限制与重试。"""

    def __init__(
        self,
        *,
        service_account_json: str,
        max_download_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
        num_retries: int = 3,
        service: Any | None = None,
    ) -> None:
        self.max_download_bytes = max_download_bytes
        self.num_retries = num_retries
        self._service = service or self._build_service(service_account_json)

    @staticmethod
    def _build_service(service_account_json: str | None) -> Any:
        if not service_account_json:
            raise ConfigurationError("GOOGLE_SERVICE_ACCOUNT_JSON is required")
        try:
            info = json.loads(service_account_json)
            creds = service_account.Credentials.from_service_account_info(
                info, scopes=SCOPES
            )
        except Exception as exc:
            raise ConfigurationError("invalid GOOGLE_SERVICE_ACCOUNT_JSON") from exc
        # 只记录认证成功，不打印服务账号邮箱（含 GCP 项目 ID），避免公开日志泄露标识
        LOGGER.info("Authenticated with Google service account")
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    @classmethod
    def from_env(cls) -> DriveReader:
        import os

        return cls(
            service_account_json=os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON"),
            max_download_bytes=int(
                os.environ.get("GDW_MAX_DOWNLOAD_BYTES", DEFAULT_MAX_DOWNLOAD_BYTES)
            ),
        )

    def iter_files(
        self,
        query: str = "trashed = false",
        *,
        page_size: int = 100,
        fields: str = DEFAULT_FIELDS,
        order_by: str = "modifiedTime desc",
    ) -> Iterator[dict[str, Any]]:
        """按 Drive v3 `q` 表达式分页产出文件元数据。"""
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "q": query,
                "pageSize": min(max(int(page_size), 1), 1000),
                "fields": fields,
                "includeItemsFromAllDrives": True,
                "supportsAllDrives": True,
            }
            if order_by:
                params["orderBy"] = order_by
            if page_token:
                params["pageToken"] = page_token
            try:
                response = (
                    self._service.files().list(**params).execute(num_retries=self.num_retries)
                )
            except Exception as exc:
                raise DriveError("Drive files.list failed") from exc
            yield from response.get("files", [])
            page_token = response.get("nextPageToken")
            if not page_token:
                break

    def get_metadata(self, file_id: str, fields: str = DEFAULT_FIELDS) -> dict[str, Any]:
        try:
            return (
                self._service.files()
                .get(
                    fileId=file_id,
                    fields=fields,
                    supportsAllDrives=True,
                )
                .execute(num_retries=self.num_retries)
            )
        except Exception as exc:
            raise DriveError("Drive files.get failed") from exc

    def download_to(self, file_id: str, destination: io.BufferedIOBase) -> int:
        """流式下载文件到可写二进制缓冲区，返回字节数。"""
        try:
            request = self._service.files().get_media(
                fileId=file_id, supportsAllDrives=True
            )
            downloader = MediaIoBaseDownload(destination, request, chunksize=8 * 1024 * 1024)
            total = 0
            done = False
            while not done:
                status, done = downloader.next_chunk(num_retries=self.num_retries)
                if status is not None:
                    total = int(status.resumable_progress)
                if total > self.max_download_bytes:
                    raise DriveError(
                        f"file {file_id} exceeds max_download_bytes={self.max_download_bytes}"
                    )
            return total
        except DriveError:
            raise
        except Exception as exc:
            raise DriveError("Drive files.get_media failed") from exc

    def download_bytes(self, file_id: str) -> bytes:
        buffer = io.BytesIO()
        size = self.download_to(file_id, buffer)
        if size > self.max_download_bytes:
            raise DriveError("downloaded file exceeds size limit")
        return buffer.getvalue()

    def export_media(self, file_id: str, mime_type: str = "text/plain") -> bytes:
        """将 Google 原生文档（如 Google Docs）导出为字节。"""
        try:
            request = self._service.files().export_media(
                fileId=file_id, mimeType=mime_type
            )
            buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(buffer, request, chunksize=8 * 1024 * 1024)
            total = 0
            done = False
            while not done:
                status, done = downloader.next_chunk(num_retries=self.num_retries)
                if status is not None:
                    total = int(status.resumable_progress)
                if total > self.max_download_bytes:
                    raise DriveError(
                        f"exported file {file_id} exceeds "
                        f"max_download_bytes={self.max_download_bytes}"
                    )
            return buffer.getvalue()
        except DriveError:
            raise
        except Exception as exc:
            raise DriveError("Drive files.export_media failed") from exc

    def download_text(
        self, file_id: str, mime_type: str = "text/plain", encoding: str = "utf-8-sig"
    ) -> str:
        """以文本方式读取文件；Google 原生文档自动走导出接口而非下载接口。"""
        metadata = self.get_metadata(file_id, fields="mimeType")
        if str(metadata.get("mimeType", "")).startswith("application/vnd.google-apps."):
            raw = self.export_media(file_id, mime_type=mime_type)
        else:
            raw = self.download_bytes(file_id)
        return raw.decode(encoding)
