"""Shared base repository helpers for Supabase DB and Storage operations."""

import logging
from typing import Any

from supabase import Client

from app.core.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)

# Buckets already confirmed public during this process lifetime.
_PUBLIC_BUCKETS: set[str] = set()


class BaseRepository:
    """Common Supabase helper utilities shared by domain repositories."""

    def __init__(self, client: Client, settings: Settings | None = None) -> None:
        self.client = client
        self.settings = settings or get_settings()

    @staticmethod
    def first_or_none(data: list[dict[str, Any]] | None) -> dict[str, Any] | None:
        """Return first row from Supabase result list, or None if empty."""
        if not data:
            return None
        return data[0]

    @staticmethod
    def fetch_rows_in(
        client: Client,
        table: str,
        columns: str,
        filter_column: str,
        values: list[str],
        order_by: str,
        page_size: int = 1000,
    ) -> list[dict[str, Any]]:
        """Read every matching row across Supabase response pages without truncation."""
        if not values:
            return []
        rows: list[dict[str, Any]] = []
        while True:
            res = (
                client.table(table)
                .select(columns, count="exact")
                .in_(filter_column, values)
                .order(order_by)
                .range(len(rows), len(rows) + page_size - 1)
                .execute()
            )
            page = res.data or []
            rows.extend(page)
            if not page or len(rows) >= (res.count or 0):
                return rows

    def upload_to_bucket(
        self,
        bucket: str,
        storage_path: str,
        content: bytes,
        content_type: str = "application/octet-stream",
        upsert: bool = True,
    ) -> str:
        """Upload raw bytes to a Supabase Storage bucket and return the path."""
        try:
            self.client.storage.from_(bucket).upload(
                path=storage_path,
                file=content,
                file_options={
                    "content-type": content_type,
                    "upsert": "true" if upsert else "false",
                },
            )
            return storage_path
        except Exception as exc:
            raise ExternalServiceError(f"Gagal mengunggah file ke storage ({bucket}): {exc}") from exc

    def ensure_public_bucket(self, bucket: str) -> None:
        """Make a Storage bucket publicly readable so object links never expire."""
        if bucket in _PUBLIC_BUCKETS:
            return
        try:
            info = self.client.storage.get_bucket(bucket)
            is_public = (
                info.get("public", False)
                if isinstance(info, dict)
                else bool(getattr(info, "public", False))
            )
            if not is_public:
                self.client.storage.update_bucket(bucket, {"public": True})
        except Exception as exc:
            logger.warning("Gagal menjadikan bucket '%s' publik: %s", bucket, exc)
            return
        _PUBLIC_BUCKETS.add(bucket)

    def get_public_url(self, bucket: str, storage_path: str | None) -> str | None:
        """Return a permanent public URL for an object in a public bucket."""
        if not storage_path:
            return None
        self.ensure_public_bucket(bucket)
        return self.client.storage.from_(bucket).get_public_url(storage_path)

    def delete_from_bucket(self, bucket: str, paths: list[str]) -> None:
        """Remove storage objects cleanly; ignore empty lists."""
        cleaned = [p for p in paths if p]
        if not cleaned:
            return
        try:
            self.client.storage.from_(bucket).remove(cleaned)
        except Exception as exc:
            raise ExternalServiceError(f"Gagal menghapus file dari storage ({bucket}): {exc}") from exc

