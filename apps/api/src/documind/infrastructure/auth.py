"""JWT verification for Supabase access tokens."""

from dataclasses import dataclass
from uuid import UUID

import jwt
from jwt import InvalidTokenError, PyJWKClient

from documind.api.errors import UnauthorizedError
from documind.settings import Settings

ASYMMETRIC_ALGORITHMS = {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "EdDSA"}


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    id: UUID
    email: str | None = None


class TokenVerifier:
    """Validates tokens against the configured Supabase project.

    Local Supabase issues legacy HS256 tokens when a symmetric JWT secret is
    configured; hosted projects should use asymmetric signing verified via JWKS.
    The browser-supplied role claim is never trusted by the API.
    """

    def __init__(self, settings: Settings) -> None:
        self._issuer = settings.supabase_jwt_issuer
        self._audience = settings.supabase_jwt_audience
        self._secret = settings.supabase_jwt_secret.get_secret_value()
        self._jwks_client = PyJWKClient(settings.supabase_jwks_url, cache_jwk_set=True)

    def verify(self, token: str) -> AuthenticatedUser:
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise UnauthorizedError("Invalid token") from exc

        algorithm = header.get("alg")
        if algorithm == "HS256" and self._secret:
            key: str | PyJWKClient = self._secret
            allowed = ["HS256"]
        elif algorithm in ASYMMETRIC_ALGORITHMS:
            try:
                key = self._jwks_client.get_signing_key_from_jwt(token).key
            except InvalidTokenError as exc:
                raise UnauthorizedError("Invalid token") from exc
            allowed = [algorithm]
        else:
            raise UnauthorizedError("Unsupported token algorithm")

        try:
            claims = jwt.decode(
                token,
                key,  # type: ignore[arg-type]
                algorithms=allowed,
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except InvalidTokenError as exc:
            raise UnauthorizedError("Invalid or expired token") from exc

        subject = claims.get("sub")
        if not isinstance(subject, str):
            raise UnauthorizedError("Invalid token subject")
        try:
            user_id = UUID(subject)
        except ValueError as exc:
            raise UnauthorizedError("Invalid token subject") from exc

        email = claims.get("email")
        return AuthenticatedUser(id=user_id, email=email if isinstance(email, str) else None)
