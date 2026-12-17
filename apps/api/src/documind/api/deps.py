"""HTTP dependencies: verified user, Supabase client and workspace service."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from documind.api.errors import UnauthorizedError
from documind.api.rate_limit import enforce_rate_limit
from documind.application.chat import ChatService
from documind.application.documents import DocumentService
from documind.application.workspaces import WorkspaceService
from documind.infrastructure.auth import AuthenticatedUser, TokenVerifier
from documind.infrastructure.embeddings import EmbeddingProvider, create_embedding_provider
from documind.infrastructure.llm import LLMProvider, create_llm_provider
from documind.infrastructure.storage import user_storage_client
from documind.infrastructure.supabase.chat import SupabaseChatRepository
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


async def rate_limit_dependency(
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    await enforce_rate_limit(str(user.id), settings)


RateLimited = Annotated[None, Depends(rate_limit_dependency)]


def get_workspace_service(
    token: Annotated[str, Depends(get_access_token)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WorkspaceService:
    client = SupabaseRestClient(settings, token)
    storage = user_storage_client(settings, token)
    return WorkspaceService(SupabaseWorkspaceRepository(client), storage, settings)


@lru_cache(maxsize=1)
def get_embedding_provider() -> EmbeddingProvider:
    return create_embedding_provider(get_settings())


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider:
    return create_llm_provider(get_settings())


def get_chat_service(
    token: Annotated[str, Depends(get_access_token)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedding_provider: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    llm_provider: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> ChatService:
    client = SupabaseRestClient(settings, token)
    repository = SupabaseChatRepository(client)
    return ChatService(repository, embedding_provider, llm_provider, settings)


def get_document_service(
    token: Annotated[str, Depends(get_access_token)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentService:
    client = SupabaseRestClient(settings, token)
    repository = SupabaseDocumentRepository(client)
    storage = user_storage_client(settings, token)
    return DocumentService(repository, storage, settings)
