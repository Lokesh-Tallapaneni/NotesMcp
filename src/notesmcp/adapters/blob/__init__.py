"""Blob storage adapters: Dropbox, Amazon S3, Google Drive."""

from pathlib import Path

from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.adapters.blob.dropbox_store import _DropboxStore
from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore
from notesmcp.adapters.blob.s3_store import _S3Store


class DropboxAdapter(BlobAdapter):
    """BlobAdapter backed by Dropbox."""

    def __init__(
        self,
        *,
        token: str,
        path: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        super().__init__(
            store=_DropboxStore(
                token=token, path=path, request_timeout=request_timeout
            ),
            cache_path=cache_path,
        )


class S3Adapter(BlobAdapter):
    """BlobAdapter backed by Amazon S3."""

    def __init__(
        self,
        *,
        bucket: str,
        key: str,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        super().__init__(
            store=_S3Store(
                bucket=bucket,
                key=key,
                region=region,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                request_timeout=request_timeout,
            ),
            cache_path=cache_path,
        )


class GoogleDriveAdapter(BlobAdapter):
    """BlobAdapter backed by Google Drive."""

    def __init__(
        self,
        *,
        token: str,
        file_id: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        super().__init__(
            store=_GoogleDriveStore(
                token=token, file_id=file_id, request_timeout=request_timeout
            ),
            cache_path=cache_path,
        )


__all__ = ["BlobAdapter", "DropboxAdapter", "GoogleDriveAdapter", "S3Adapter"]
