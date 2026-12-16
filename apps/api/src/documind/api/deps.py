"""HTTP dependencies: verified user, Supabase client and workspace service."""

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from documind.api.errors import UnauthorizedError
from documind.application.documents import DocumentService
from documind.application.workspaces import WorkspaceService
from documind.infrastructure.auth import AuthenticatedUser, TokenVerifier
from documind.infrastructure.storage import user_storage_client
from documind.infrastructure.supabase.documents import SupabaseDocumentRepository
from documind.infrastructure.supabase.rest import (
    SupabaseRestClient,
    SupabaseWorkspaceRepository,
)
from documind.settings import Settings, get_settings

bearer_scheme = HTTPBearer(auto_error=False)


def get_token_verifier(
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenVerifier:
    return TokenVerifier(settings)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    return verifier.verify(credentials.credentials)


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]


def get_access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    return credentials.credentials


def get_workspace_service(
    token: Annotated[str, Depends(get_access_token)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WorkspaceService:
    client = SupabaseRestClient(settings, token)
    return WorkspaceService(SupabaseWorkspaceRepository(client))


def get_document_service(
    token: Annotated[str, Depends(get_access_token)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentService:
    client = SupabaseRestClient(settings, token)
    repository = SupabaseDocumentRepository(client)
    storage = user_storage_client(settings, token)
    return DocumentService(repository, storage, settings)
