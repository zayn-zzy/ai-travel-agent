"""Security tests for local Cognito access-token verification."""

from __future__ import annotations

import asyncio
import base64
import time
from typing import TYPE_CHECKING

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from travel_planner.auth.security import (
    AuthenticationUnavailable,
    CognitoAccessTokenVerifier,
    InvalidAccessToken,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

ISSUER = "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_TESTPOOL"
AUDIENCE = "testpublicclientid"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
KEY_ID = "test-signing-key"


class FakeJwksFetcher:
    """Deterministic JWKS transport that never accesses the network."""

    def __init__(
        self,
        payload: Mapping[str, object],
        *,
        failure: bool = False,
    ) -> None:
        self.payload = payload
        self.failure = failure
        self.calls: list[tuple[str, float]] = []

    async def fetch(self, url: str, *, timeout_seconds: float) -> Mapping[str, object]:
        self.calls.append((url, timeout_seconds))
        if self.failure:
            raise AuthenticationUnavailable
        return self.payload


class MutableClock:
    """Monotonic clock used to exercise cache refresh policy."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_valid_access_token_returns_minimal_principal_and_reuses_cached_key() -> None:
    """A valid Cognito token is verified locally and raw claims are not propagated."""
    private_key = _private_key()
    fetcher = FakeJwksFetcher(_jwks(private_key))
    verifier = _verifier(fetcher)
    now = int(time.time())
    claims = _claims(now)
    claims.update(
        {
            "sub": "opaque.user@cognito.example",
            "scope": "trips:read trips:write trips:read",
            "username": "traveler@example.com",
        }
    )
    first_token = _token(private_key, claims)
    second_token = _token(private_key, {**claims, "jti": "second-token"})

    async def exercise() -> None:
        first = await verifier.verify(first_token)
        second = await verifier.verify(second_token)

        assert first.sub == "opaque.user@cognito.example"
        assert first.username == "traveler@example.com"
        assert first.scopes == frozenset({"trips:read", "trips:write"})
        assert first.has_scope("trips:write") is True
        assert first.has_scope("admin") is False
        assert second.sub == first.sub

    asyncio.run(exercise())

    assert fetcher.calls == [(JWKS_URL, 1.5)]


@pytest.mark.parametrize(
    "claim_changes",
    [
        {"iss": "https://cognito-idp.ap-northeast-1.amazonaws.com/wrong-pool"},
        {"client_id": "wrongclientid", "aud": AUDIENCE},
        {"token_use": "id", "aud": AUDIENCE},
        {"exp": 1},
        {"client_id": None},
        {"iat": "not-an-integer"},
        {"scope": "valid never valid\x00scope"},
    ],
)
def test_invalid_cognito_claims_are_rejected(claim_changes: dict[str, object]) -> None:
    """Issuer, expiry, client_id, token_use, timestamps, and scopes fail closed."""
    private_key = _private_key()
    fetcher = FakeJwksFetcher(_jwks(private_key))
    verifier = _verifier(fetcher)
    claims = _claims(int(time.time()))
    for name, value in claim_changes.items():
        if value is None:
            claims.pop(name, None)
        else:
            claims[name] = value

    with pytest.raises(InvalidAccessToken, match=r"^invalid_access_token$"):
        asyncio.run(verifier.verify(_token(private_key, claims)))


def test_token_lifetime_over_one_hour_is_rejected() -> None:
    """The API enforces the documented short-lived access-token policy."""
    private_key = _private_key()
    verifier = _verifier(FakeJwksFetcher(_jwks(private_key)))
    now = int(time.time())
    claims = _claims(now)
    claims["exp"] = now + 3601

    with pytest.raises(InvalidAccessToken):
        asyncio.run(verifier.verify(_token(private_key, claims)))


def test_signature_algorithm_kid_and_key_are_required() -> None:
    """Algorithm confusion, absent key IDs, and mismatched signatures are rejected."""
    trusted_key = _private_key()
    attacker_key = _private_key()
    fetcher = FakeJwksFetcher(_jwks(trusted_key))
    verifier = _verifier(fetcher)
    claims = _claims(int(time.time()))
    missing_kid = jwt.encode(claims, trusted_key, algorithm="RS256")
    wrong_algorithm = jwt.encode(
        claims,
        "attacker-controlled-hmac-secret-that-is-long-enough",
        algorithm="HS256",
        headers={"kid": KEY_ID},
    )
    wrong_signature = _token(attacker_key, claims)

    for token in (missing_kid, wrong_algorithm, wrong_signature):
        with pytest.raises(InvalidAccessToken):
            asyncio.run(verifier.verify(token))


def test_unknown_kid_refresh_is_rate_limited() -> None:
    """Attacker-controlled key IDs cannot trigger one JWKS request per token."""
    trusted_key = _private_key()
    unknown_key = _private_key()
    clock = MutableClock()
    fetcher = FakeJwksFetcher(_jwks(trusted_key))
    verifier = _verifier(fetcher, clock=clock)
    claims = _claims(int(time.time()))

    asyncio.run(verifier.verify(_token(trusted_key, claims)))
    with pytest.raises(InvalidAccessToken):
        asyncio.run(verifier.verify(_token(unknown_key, claims, kid="unknown-key-one")))
    assert len(fetcher.calls) == 1

    clock.now += 5.1
    with pytest.raises(InvalidAccessToken):
        asyncio.run(verifier.verify(_token(unknown_key, claims, kid="unknown-key-two")))
    assert len(fetcher.calls) == 2


def test_jwks_failure_and_oversized_key_set_are_unavailable_not_tokens() -> None:
    """Transport failure and an unbounded signing set fail closed as service errors."""
    private_key = _private_key()
    claims = _claims(int(time.time()))
    token = _token(private_key, claims)
    failed_fetcher = FakeJwksFetcher(
        {"keys": []},
        failure=True,
    )
    extra_keys = [_jwk(_private_key(), kid=f"key-{index}") for index in range(5)]

    with pytest.raises(AuthenticationUnavailable, match=r"^authentication_unavailable$"):
        asyncio.run(_verifier(failed_fetcher).verify(token))
    with pytest.raises(AuthenticationUnavailable):
        asyncio.run(
            _verifier(FakeJwksFetcher({"keys": extra_keys})).verify(token),
        )

    assert failed_fetcher.calls == [(JWKS_URL, 1.5)]


def _verifier(
    fetcher: FakeJwksFetcher,
    *,
    clock: MutableClock | None = None,
) -> CognitoAccessTokenVerifier:
    return CognitoAccessTokenVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        jwks_url=JWKS_URL,
        jwks_timeout_seconds=1.5,
        jwks_cache_ttl_seconds=300,
        jwks_refresh_cooldown_seconds=5,
        jwks_max_keys=4,
        clock_skew_seconds=0,
        max_token_lifetime_seconds=3600,
        fetcher=fetcher,
        clock=clock if clock is not None else time.monotonic,
    )


def _private_key() -> RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _claims(now: int) -> dict[str, object]:
    return {
        "client_id": AUDIENCE,
        "exp": now + 600,
        "iat": now,
        "iss": ISSUER,
        "scope": "trips:read",
        "sub": "cognito-subject",
        "token_use": "access",
        "username": "traveler",
    }


def _token(
    private_key: RSAPrivateKey,
    claims: Mapping[str, object],
    *,
    kid: str = KEY_ID,
) -> str:
    return jwt.encode(dict(claims), private_key, algorithm="RS256", headers={"kid": kid})


def _jwks(private_key: RSAPrivateKey) -> dict[str, object]:
    return {"keys": [_jwk(private_key)]}


def _jwk(private_key: RSAPrivateKey, *, kid: str = KEY_ID) -> dict[str, object]:
    numbers = private_key.public_key().public_numbers()
    return {
        "alg": "RS256",
        "e": _base64url_uint(numbers.e),
        "kid": kid,
        "kty": "RSA",
        "n": _base64url_uint(numbers.n),
        "use": "sig",
    }


def _base64url_uint(value: int) -> str:
    size = max(1, (value.bit_length() + 7) // 8)
    encoded = base64.urlsafe_b64encode(value.to_bytes(size, "big"))
    return encoded.rstrip(b"=").decode("ascii")
