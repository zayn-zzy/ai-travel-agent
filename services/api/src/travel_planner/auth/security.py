"""Local validation for Amazon Cognito access tokens."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from hmac import compare_digest
from time import monotonic
from typing import TYPE_CHECKING, Protocol, cast

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK
from jwt.exceptions import PyJWKError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_ALGORITHM = "RS256"
_MAX_JWKS_BYTES = 64 * 1024
_MAX_TOKEN_BYTES = 16 * 1024
_MAX_SCOPES = 64
_MAX_SCOPE_CLAIM_LENGTH = 4096
_KID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9:._/-]{1,128}$")


class InvalidAccessToken(Exception):
    """A bearer token failed a local authenticity or claims check."""

    def __init__(self) -> None:
        super().__init__("invalid_access_token")


class AuthenticationUnavailable(Exception):
    """Cognito signing keys could not be safely obtained."""

    def __init__(self) -> None:
        super().__init__("authentication_unavailable")


@dataclass(frozen=True, slots=True)
class CurrentPrincipal:
    """Authenticated Cognito identity carried into application use cases."""

    sub: str
    username: str | None
    scopes: frozenset[str]

    def has_scope(self, scope: str) -> bool:
        """Return whether the access token grants one exact OAuth scope."""
        return scope in self.scopes


class AccessTokenVerifier(Protocol):
    """Structural boundary used by the FastAPI authentication dependency."""

    async def verify(self, token: str) -> CurrentPrincipal:
        """Validate one bearer token without returning its raw claims."""


class JwksFetcher(Protocol):
    """Asynchronous, injectable Cognito JWKS transport."""

    async def fetch(self, url: str, *, timeout_seconds: float) -> Mapping[str, object]:
        """Fetch one JWKS JSON object within the supplied timeout."""


class HttpJwksFetcher:
    """Fetch a small JWKS document without blocking the event loop."""

    async def fetch(self, url: str, *, timeout_seconds: float) -> Mapping[str, object]:
        timeout = httpx.Timeout(timeout_seconds)
        try:
            async with (
                httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=timeout,
                    trust_env=False,
                ) as client,
                client.stream(
                    "GET",
                    url,
                    headers={"Accept": "application/json"},
                ) as response,
            ):
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if not content_type.lower().startswith("application/json"):
                    raise AuthenticationUnavailable
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > _MAX_JWKS_BYTES:
                        raise AuthenticationUnavailable
        except (httpx.HTTPError, json.JSONDecodeError, UnicodeDecodeError):
            raise AuthenticationUnavailable from None

        try:
            payload: object = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise AuthenticationUnavailable from None
        if not isinstance(payload, dict):
            raise AuthenticationUnavailable
        return cast("dict[str, object]", payload)


class CognitoJwksCache:
    """Bounded in-memory signing-key cache with refresh-storm protection."""

    def __init__(
        self,
        *,
        jwks_url: str,
        fetcher: JwksFetcher,
        timeout_seconds: float,
        cache_ttl_seconds: int,
        refresh_cooldown_seconds: float,
        max_keys: int,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._jwks_url = jwks_url
        self._fetcher = fetcher
        self._timeout_seconds = timeout_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._refresh_cooldown_seconds = refresh_cooldown_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._keys: dict[str, PyJWK] = {}
        self._expires_at = 0.0
        self._next_refresh_at = 0.0
        self._last_refresh_failed = False
        self._refresh_lock = asyncio.Lock()

    async def get_signing_key(self, kid: str) -> PyJWK:
        """Return a cached key or perform at most one bounded refresh."""
        now = self._clock()
        cached_key = self._keys.get(kid)
        if cached_key is not None and now < self._expires_at:
            return cached_key

        async with self._refresh_lock:
            now = self._clock()
            cached_key = self._keys.get(kid)
            if cached_key is not None and now < self._expires_at:
                return cached_key
            if now < self._next_refresh_at:
                if self._last_refresh_failed or now >= self._expires_at:
                    raise AuthenticationUnavailable
                raise InvalidAccessToken

            self._next_refresh_at = now + self._refresh_cooldown_seconds
            try:
                payload = await self._fetcher.fetch(
                    self._jwks_url,
                    timeout_seconds=self._timeout_seconds,
                )
                refreshed_keys = self._parse_keys(payload)
            except AuthenticationUnavailable:
                self._last_refresh_failed = True
                raise

            refreshed_at = self._clock()
            self._keys = refreshed_keys
            self._expires_at = refreshed_at + self._cache_ttl_seconds
            self._next_refresh_at = refreshed_at + self._refresh_cooldown_seconds
            self._last_refresh_failed = False
            refreshed_key = self._keys.get(kid)
            if refreshed_key is None:
                raise InvalidAccessToken
            return refreshed_key

    def _parse_keys(self, payload: Mapping[str, object]) -> dict[str, PyJWK]:
        keys = payload.get("keys")
        if not isinstance(keys, list) or not 1 <= len(keys) <= self._max_keys:
            raise AuthenticationUnavailable

        parsed: dict[str, PyJWK] = {}
        for raw_key in keys:
            if not isinstance(raw_key, dict):
                raise AuthenticationUnavailable
            key_data = cast("dict[str, object]", raw_key)
            kid = key_data.get("kid")
            modulus = key_data.get("n")
            exponent = key_data.get("e")
            if (
                not isinstance(kid, str)
                or _KID_PATTERN.fullmatch(kid) is None
                or kid in parsed
                or key_data.get("kty") != "RSA"
                or key_data.get("alg") != _ALGORITHM
                or key_data.get("use") != "sig"
                or not isinstance(modulus, str)
                or not modulus
                or not isinstance(exponent, str)
                or not exponent
            ):
                raise AuthenticationUnavailable
            try:
                parsed[kid] = PyJWK.from_dict(key_data, algorithm=_ALGORITHM)
            except (PyJWKError, KeyError, TypeError, ValueError):
                raise AuthenticationUnavailable from None
        return parsed


class CognitoAccessTokenVerifier:
    """Verify Cognito access-token signatures and security-sensitive claims."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str,
        jwks_timeout_seconds: float,
        jwks_cache_ttl_seconds: int,
        jwks_refresh_cooldown_seconds: float,
        jwks_max_keys: int,
        clock_skew_seconds: int,
        max_token_lifetime_seconds: int,
        fetcher: JwksFetcher | None = None,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._clock_skew_seconds = clock_skew_seconds
        self._max_token_lifetime_seconds = max_token_lifetime_seconds
        self._jwks = CognitoJwksCache(
            jwks_url=jwks_url,
            fetcher=fetcher if fetcher is not None else HttpJwksFetcher(),
            timeout_seconds=jwks_timeout_seconds,
            cache_ttl_seconds=jwks_cache_ttl_seconds,
            refresh_cooldown_seconds=jwks_refresh_cooldown_seconds,
            max_keys=jwks_max_keys,
            clock=clock,
        )

    async def verify(self, token: str) -> CurrentPrincipal:
        """Return a minimal principal after all local JWT checks succeed."""
        if not token or len(token.encode("utf-8")) > _MAX_TOKEN_BYTES:
            raise InvalidAccessToken
        try:
            header = jwt.get_unverified_header(token)
        except (InvalidTokenError, TypeError, ValueError):
            raise InvalidAccessToken from None

        kid = header.get("kid")
        if (
            header.get("alg") != _ALGORITHM
            or not isinstance(kid, str)
            or _KID_PATTERN.fullmatch(kid) is None
            or "crit" in header
        ):
            raise InvalidAccessToken

        signing_key = await self._jwks.get_signing_key(kid)
        try:
            raw_claims = jwt.decode(
                token,
                key=signing_key,
                algorithms=[_ALGORITHM],
                issuer=self._issuer,
                leeway=self._clock_skew_seconds,
                options={
                    "require": ["client_id", "exp", "iat", "iss", "sub", "token_use"],
                    "verify_aud": False,
                },
            )
        except (InvalidTokenError, TypeError, ValueError):
            raise InvalidAccessToken from None
        if not isinstance(raw_claims, dict):
            raise InvalidAccessToken
        claims = cast("dict[str, object]", raw_claims)

        token_use = _required_text(claims, "token_use", max_length=16)
        client_id = _required_text(claims, "client_id", max_length=128)
        issued_at = _required_int(claims, "iat")
        expires_at = _required_int(claims, "exp")
        if (
            token_use != "access"
            or not compare_digest(client_id, self._audience)
            or expires_at <= issued_at
            or expires_at - issued_at > self._max_token_lifetime_seconds
        ):
            raise InvalidAccessToken

        subject = _required_text(claims, "sub", max_length=255)
        username = _optional_username(claims.get("username"))
        scopes = _parse_scopes(claims.get("scope"))
        return CurrentPrincipal(sub=subject, username=username, scopes=scopes)


@lru_cache(maxsize=4)
def build_cached_cognito_verifier(
    *,
    issuer: str,
    audience: str,
    jwks_url: str,
    jwks_timeout_seconds: float,
    jwks_cache_ttl_seconds: int,
    jwks_refresh_cooldown_seconds: float,
    jwks_max_keys: int,
    clock_skew_seconds: int,
    max_token_lifetime_seconds: int,
) -> CognitoAccessTokenVerifier:
    """Build a process-shared verifier while bounding distinct configurations."""
    return CognitoAccessTokenVerifier(
        issuer=issuer,
        audience=audience,
        jwks_url=jwks_url,
        jwks_timeout_seconds=jwks_timeout_seconds,
        jwks_cache_ttl_seconds=jwks_cache_ttl_seconds,
        jwks_refresh_cooldown_seconds=jwks_refresh_cooldown_seconds,
        jwks_max_keys=jwks_max_keys,
        clock_skew_seconds=clock_skew_seconds,
        max_token_lifetime_seconds=max_token_lifetime_seconds,
    )


def _required_text(claims: Mapping[str, object], name: str, *, max_length: int) -> str:
    value = claims.get(name)
    if (
        not isinstance(value, str)
        or not value
        or len(value) > max_length
        or any(ord(character) < 32 for character in value)
    ):
        raise InvalidAccessToken
    return value


def _required_int(claims: Mapping[str, object], name: str) -> int:
    value = claims.get(name)
    if not isinstance(value, int) or isinstance(value, bool):
        raise InvalidAccessToken
    return value


def _optional_username(value: object) -> str | None:
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 256
        or any(ord(character) < 32 for character in value)
    ):
        raise InvalidAccessToken
    return value


def _parse_scopes(value: object) -> frozenset[str]:
    if value is None:
        return frozenset()
    if not isinstance(value, str) or len(value) > _MAX_SCOPE_CLAIM_LENGTH:
        raise InvalidAccessToken
    scopes = value.split()
    if len(scopes) > _MAX_SCOPES or any(
        _SCOPE_PATTERN.fullmatch(scope) is None for scope in scopes
    ):
        raise InvalidAccessToken
    return frozenset(scopes)
