"""Shared test helpers and Supabase local fixtures."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def load_repo_env() -> None:
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        cleaned = value.strip()
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {'"', "'"}:
            cleaned = cleaned[1:-1]
        os.environ.setdefault(key.strip(), cleaned)


load_repo_env()


@dataclass(frozen=True)
class LocalSupabase:
    api_url: str
    anon_key: str
    service_key: str

    @classmethod
    def from_env(cls) -> LocalSupabase:
        return cls(
            api_url=os.environ.get("SUPABASE_URL", "http://127.0.0.1:54321").rstrip("/"),
            anon_key=os.environ.get("SUPABASE_PUBLISHABLE_KEY", ""),
            service_key=os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""),
        )


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str
    password: str
    access_token: str


def _require_local_supabase() -> LocalSupabase:
    supabase = LocalSupabase.from_env()
    if not supabase.anon_key or not supabase.service_key:
        raise RuntimeError(
            "Local Supabase keys are missing. Run `supabase start` and `make bootstrap`."
        )
    try:
        response = httpx.get(f"{supabase.api_url}/auth/v1/health", timeout=5.0)
    except httpx.HTTPError as exc:
        raise RuntimeError("Local Supabase is not reachable. Is `supabase start` running?") from exc
    if response.status_code != 200:
        raise RuntimeError("Local Supabase health check failed")
    return supabase


@pytest.fixture(scope="session")
def local_supabase() -> LocalSupabase:
    return _require_local_supabase()


def create_user(supabase: LocalSupabase) -> AuthUser:
    email = f"test-{uuid.uuid4().hex[:12]}@example.com"
    password = "local-test-password-123"
    admin_headers = {
        "apikey": supabase.service_key,
        "Authorization": f"Bearer {supabase.service_key}",
    }
    with httpx.Client(timeout=10.0) as client:
        created = client.post(
            f"{supabase.api_url}/auth/v1/admin/users",
            headers=admin_headers,
            json={"email": email, "password": password, "email_confirm": True},
        )
        created.raise_for_status()
        user_id = created.json()["id"]

        signed_in = client.post(
            f"{supabase.api_url}/auth/v1/token",
            params={"grant_type": "password"},
            headers={"apikey": supabase.anon_key},
            json={"email": email, "password": password},
        )
        signed_in.raise_for_status()
        token = signed_in.json()["access_token"]
    return AuthUser(id=user_id, email=email, password=password, access_token=token)


def delete_user(supabase: LocalSupabase, user: AuthUser) -> None:
    admin_headers = {
        "apikey": supabase.service_key,
        "Authorization": f"Bearer {supabase.service_key}",
    }
    with httpx.Client(timeout=10.0) as client:
        listed = client.get(
            f"{supabase.api_url}/rest/v1/workspaces",
            params={"select": "id"},
            headers=rest_headers(supabase, user),
        )
        if listed.status_code == 200:
            for row in listed.json():
                client.delete(
                    f"{supabase.api_url}/rest/v1/workspaces",
                    params={"id": f"eq.{row['id']}"},
                    headers=rest_headers(supabase, user),
                )
        client.delete(
            f"{supabase.api_url}/auth/v1/admin/users/{user.id}",
            headers=admin_headers,
        )


@pytest.fixture
def user_factory(local_supabase: LocalSupabase) -> Iterator[Callable[[], AuthUser]]:
    created: list[AuthUser] = []

    def factory() -> AuthUser:
        user = create_user(local_supabase)
        created.append(user)
        return user

    yield factory
    for user in created:
        delete_user(local_supabase, user)


def rest_headers(supabase: LocalSupabase, user: AuthUser) -> dict[str, str]:
    return {
        "apikey": supabase.anon_key,
        "Authorization": f"Bearer {user.access_token}",
        "Content-Type": "application/json",
    }
