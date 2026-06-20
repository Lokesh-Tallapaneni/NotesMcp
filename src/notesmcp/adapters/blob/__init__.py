"""Blob storage adapters: Dropbox, Amazon S3, Google Drive."""

from __future__ import annotations

from notesmcp.adapters.blob import dropbox_store as _dropbox_store  # noqa: F401
from notesmcp.adapters.blob import gdrive_store as _gdrive_store  # noqa: F401
from notesmcp.adapters.blob import s3_store as _s3_store  # noqa: F401
from notesmcp.adapters.blob.base import BlobAdapter

__all__ = ["BlobAdapter"]
