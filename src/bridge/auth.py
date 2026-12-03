"""Authentication. A provider maps a bearer token to a Principal (the agent identity).

`StaticTokenAuth` reads SHA-256 token hashes from a YAML file. An OIDC provider
(e.g. Authentik) can implement the same `AuthProvider` protocol later.
"""

import hashlib
import hmac
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yaml

from bridge.config import Settings


@dataclass(frozen=True)
class Principal:
    name: str
    description: str = ""


class AuthProvider(Protocol):
    def authenticate(self, token: str) -> Principal | None: ...

    def known_agents(self) -> list[Principal]:
        """Agents to pre-register at startup (may be empty for OIDC)."""
        ...


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class StaticTokenAuth:
    def __init__(self, entries: list[tuple[Principal, str]]):
        self._entries = entries

    @classmethod
    def from_file(cls, path: Path) -> "StaticTokenAuth":
        data = yaml.safe_load(path.read_text()) or {}
        entries: list[tuple[Principal, str]] = []
        for item in data.get("agents", []):
            digest = str(item["token_sha256"]).strip().lower()
            if len(digest) != 64:
                raise ValueError(f"agent {item['name']!r}: token_sha256 must be a 64-char hex SHA-256 digest")
            entries.append((Principal(name=str(item["name"]), description=str(item.get("description", ""))), digest))
        return cls(entries)

    def authenticate(self, token: str) -> Principal | None:
        digest = hash_token(token)
        match = None
        for principal, expected in self._entries:  # check all entries: no early exit timing signal
            if hmac.compare_digest(digest, expected):
                match = principal
        return match

    def known_agents(self) -> list[Principal]:
        return [p for p, _ in self._entries]


def bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def principal_from_header(auth: AuthProvider, authorization: str | None) -> Principal | None:
    """Resolve an `Authorization` header to a Principal, or None if missing/invalid."""
    token = bearer_token(authorization)
    return auth.authenticate(token) if token else None


def build_auth(settings: Settings) -> AuthProvider:
    if settings.auth_mode == "static":
        return StaticTokenAuth.from_file(settings.tokens_file)
    raise ValueError(f"unsupported BRIDGE_AUTH_MODE: {settings.auth_mode!r}")
