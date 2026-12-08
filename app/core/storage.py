"""Thin async wrapper around the Supabase Storage REST API.

All storage access goes through this module so the backend can later be
swapped (S3, local disk, ...) without touching the domain code.
"""
from urllib.parse import quote

import httpx

from app.core.config import settings


class StorageError(Exception):
    """Raised when the storage backend returns an error or is misconfigured."""


class SupabaseStorage:
    def __init__(self, url: str, service_key: str, bucket: str, timeout: float = 60.0):
        # Accept both "https://<id>.supabase.co" and the REST API form ".../rest/v1"
        base = url.strip().rstrip("/")
        if base.endswith("/rest/v1"):
            base = base[: -len("/rest/v1")]
        self.base_url = base
        self.service_key = service_key
        self.bucket = bucket
        self.timeout = timeout

    def _headers(self, extra: dict | None = None) -> dict:
        if not self.base_url or not self.service_key:
            raise StorageError("Supabase storage is not configured (SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY).")
        headers = {
            "Authorization": f"Bearer {self.service_key}",
            "apikey": self.service_key,
        }
        if extra:
            headers.update(extra)
        return headers

    def _object_url(self, path: str, action: str = "object") -> str:
        return f"{self.base_url}/storage/v1/{action}/{self.bucket}/{quote(path)}"

    @staticmethod
    def _raise_for_status(response: httpx.Response, action: str) -> None:
        if response.status_code >= 400:
            raise StorageError(f"Storage {action} failed ({response.status_code}): {response.text[:300]}")

    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        headers = self._headers({"Content-Type": content_type, "x-upsert": "false"})
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self._object_url(path), content=data, headers=headers)
        except httpx.HTTPError as exc:
            raise StorageError(f"Storage upload failed: {exc}") from exc
        self._raise_for_status(response, "upload")

    async def delete(self, paths: list[str]) -> None:
        if not paths:
            return
        headers = self._headers({"Content-Type": "application/json"})
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.request(
                    "DELETE",
                    f"{self.base_url}/storage/v1/object/{self.bucket}",
                    json={"prefixes": paths},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise StorageError(f"Storage delete failed: {exc}") from exc
        self._raise_for_status(response, "delete")

    async def create_signed_url(self, path: str, expires_in: int = 3600) -> str:
        headers = self._headers({"Content-Type": "application/json"})
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    self._object_url(path, action="object/sign"),
                    json={"expiresIn": expires_in},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise StorageError(f"Storage signed URL failed: {exc}") from exc
        self._raise_for_status(response, "signed URL")

        signed = response.json().get("signedURL") or response.json().get("signedUrl")
        if not signed:
            raise StorageError("Storage did not return a signed URL.")
        # Supabase returns a path relative to /storage/v1
        if signed.startswith("http"):
            return signed
        return f"{self.base_url}/storage/v1{signed if signed.startswith('/') else '/' + signed}"


storage = SupabaseStorage(
    url=settings.SUPABASE_URL,
    service_key=settings.SUPABASE_SERVICE_ROLE_KEY,
    bucket=settings.SUPABASE_STORAGE_BUCKET,
)
