"""JWT verification unit tests."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from documind.api.errors import UnauthorizedError
from documind.infrastructure.auth import TokenVerifier
from documind.settings import Settings

SECRET = "unit-test-secret-with-enough-length-123456"
USER_ID = "11111111-1111-4111-8111-111111111111"
ISSUER = "http://127.0.0.1:54321/auth/v1"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "supabase_jwt_secret": SECRET,
        "supabase_jwt_issuer": ISSUER,
        "supabase_jwt_audience": "authenticated",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _token(
    *,
    secret: str = SECRET,
    sub: str = USER_ID,
    iss: str = ISSUER,
    aud: str = "authenticated",
    exp_delta: int = 300,
    algorithm: str = "HS256",
) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": sub,
            "iss": iss,
            "aud": aud,
            "role": "authenticated",
            "exp": now + timedelta(seconds=exp_delta),
            "iat": now,
        },
        secret,
        algorithm=algorithm,
    )


def test_valid_token_returns_user() -> None:
    verifier = TokenVerifier(_settings())
    user = verifier.verify(_token())
    assert str(user.id) == USER_ID


def test_expired_token_rejected() -> None:
    verifier = TokenVerifier(_settings())
    with pytest.raises(UnauthorizedError):
        verifier.verify(_token(exp_delta=-10))


def test_wrong_issuer_rejected() -> None:
    verifier = TokenVerifier(_settings())
    with pytest.raises(UnauthorizedError):
        verifier.verify(_token(iss="http://evil.example/auth/v1"))


def test_wrong_audience_rejected() -> None:
    verifier = TokenVerifier(_settings())
    with pytest.raises(UnauthorizedError):
        verifier.verify(_token(aud="service_role"))


def test_wrong_signature_rejected() -> None:
    verifier = TokenVerifier(_settings())
    with pytest.raises(UnauthorizedError):
        verifier.verify(_token(secret="another-secret-with-enough-length-123456"))


def test_hs256_rejected_without_configured_secret() -> None:
    verifier = TokenVerifier(_settings(supabase_jwt_secret=""))
    with pytest.raises(UnauthorizedError):
        verifier.verify(_token())


def test_alg_none_rejected() -> None:
    verifier = TokenVerifier(_settings())
    token = jwt.encode(
        {
            "sub": USER_ID,
            "iss": ISSUER,
            "aud": "authenticated",
            "exp": datetime.now(UTC) + timedelta(seconds=300),
        },
        key="",
        algorithm="none",
    )
    with pytest.raises(UnauthorizedError):
        verifier.verify(token)
