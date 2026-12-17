"""Private Supabase Storage adapter with bounded streaming."""

from pathlib import Path

import httpx

from documind.api.errors import UpstreamError
from documind.settings import Settings


class StorageError(Exception):
    def __init__(
        self, code: str, *, retryable: bool = False, status_code: int | None = None
    ) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.status_code = status_code


class SupabaseStorageClient:
    """Calls the Supabase Storage REST API using caller or server credentials."""

    def __init__(
        self,
        settings: Settings,
        *,
        api_key: str,
        bearer_token: str,
    ) -> None:
        self._base_url = str(settings.supabase_url).rstrip("/") + "/storage/v1"
        self._bucket = settings.storage_bucket
        self._headers = {
            "apikey": api_key,
            "Authorization": f"Bearer {bearer_token}",
        }

    def upload_from_file(self, key: str, path: Path, content_type: str) -> None:
        url = f"{self._base_url}/object/{self._bucket}/{key}"
        size = path.stat().st_size
        headers = {
            **self._headers,
            "Content-Type": content_type,
            "Content-Length": str(size),
            "x-upsert": "false",
        }
        try:
            with path.open("rb") as handle, httpx.Client(timeout=30.0) as client:
                chunks = iter(lambda: handle.read(65536), b"")
                response = client.post(url, headers=headers, content=chunks)
        except httpx.HTTPError as exc:
            raise UpstreamError("Storage service unavailable") from exc
        if response.status_code >= 400:
            raise UpstreamError("Could not store the uploaded file")

    def delete_object(self, key: str) -> None:
        self.delete_objects([key])

    def delete_objects(self, keys: list[str]) -> None:
        if not keys:
            return
        url = f"{self._base_url}/object/{self._bucket}"
        for start in range(0, len(keys), 100):
            batch = keys[start : start + 100]
            try:
                with httpx.Client(timeout=30.0) as client:
                    response = client.request(
                        "DELETE",
                        url,
                        headers={**self._headers, "Content-Type": "application/json"},
                        json={"prefixes": batch},
                    )
            except httpx.HTTPError as exc:
                raise StorageError("storage_unavailable", retryable=True) from exc
            if response.status_code >= 400:
                text = response.text.lower()
                if response.status_code == 404 or "not found" in text:
                    continue
                raise StorageError(
                    "storage_delete_failed",
                    retryable=True,
                    status_code=response.status_code,
                )

    def download_to_file(self, key: str, destination: Path, max_bytes: int) -> None:
        url = f"{self._base_url}/object/{self._bucket}/{key}"
        try:
            with (
                httpx.Client(timeout=30.0) as client,
                client.stream("GET", url, headers=self._headers) as response,
            ):
                if response.status_code >= 400:
                    code = (
                        "storage_object_missing"
                        if response.status_code in {400, 404}
                        else "storage_download_failed"
                    )
                    retryable = response.status_code >= 500 or response.status_code == 429
                    raise StorageError(
                        code,
                        retryable=retryable,
                        status_code=response.status_code,
                    )
                written = 0
                with destination.open("wb") as handle:
                    for chunk in response.iter_bytes():
                        written += len(chunk)
                        if written > max_bytes:
                            raise StorageError(
                                "file_too_large",
                                retryable=False,
                                status_code=response.status_code,
                            )
                        handle.write(chunk)
        except httpx.HTTPError as exc:
            raise StorageError("storage_unavailable", retryable=True) from exc

    def signed_url(self, key: str, expires_in: int) -> str:
        url = f"{self._base_url}/object/sign/{self._bucket}/{key}"
        try:
            with httpx.Client(timeout=20.0) as client:
                response = client.post(
                    url,
                    headers={**self._headers, "Content-Type": "application/json"},
                    json={"expiresIn": expires_in},
                )
        except httpx.HTTPError as exc:
            raise UpstreamError("Storage service unavailable") from exc
        if response.status_code >= 400:
            raise UpstreamError("Could not create source link")
        body = response.json()
        signed = body.get("signedURL") or body.get("signedUrl")
        if not isinstance(signed, str):
            raise UpstreamError("Could not create source link")
        if signed.startswith("/"):
            return f"{self._base_url}{signed}"
        return signed


def user_storage_client(settings: Settings, access_token: str) -> SupabaseStorageClient:
    return SupabaseStorageClient(
        settings,
        api_key=settings.supabase_publishable_key,
        bearer_token=access_token,
    )


def worker_storage_client(settings: Settings) -> SupabaseStorageClient:
    service_key = settings.supabase_service_role_key.get_secret_value()
    return SupabaseStorageClient(
        settings,
        api_key=service_key,
        bearer_token=service_key,
    )
