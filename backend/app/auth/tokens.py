"""Bearer session tokens and API keys.

Both are 256-bit random secrets. Only their SHA-256 is stored: they have far too much
entropy to brute-force, so a fast hash is enough (a slow one like Argon2 is for low-entropy
passwords). Comparisons use hmac.compare_digest.

    session token:  tdgs_<43 url-safe chars>
    API key:        tdg_<8 hex prefix>_<43 url-safe chars>

The fixed prefixes make leaked credentials easy to find with secret scanners.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

SESSION_PREFIX = "tdgs_"
API_KEY_PATTERN = re.compile(r"^tdg_([0-9a-f]{8})_([A-Za-z0-9_-]{43})$")
SESSION_PATTERN = re.compile(r"^tdgs_[A-Za-z0-9_-]{43}$")


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def digest_matches(stored: str, candidate: str) -> bool:
    return hmac.compare_digest(stored, candidate)


def new_session_token() -> str:
    return SESSION_PREFIX + secrets.token_urlsafe(32)


def is_session_token(value: str) -> bool:
    return bool(SESSION_PATTERN.match(value))


@dataclass(frozen=True)
class NewApiKey:
    prefix: str
    secret_hash: str
    plaintext: str


def new_api_key() -> NewApiKey:
    prefix = secrets.token_hex(4)
    secret = secrets.token_urlsafe(32)
    return NewApiKey(prefix=prefix, secret_hash=sha256(secret), plaintext=f"tdg_{prefix}_{secret}")


def split_api_key(value: str) -> tuple[str, str] | None:
    """(prefix, secret) for a well-formed key, else None."""
    match = API_KEY_PATTERN.match(value)
    return (match[1], match[2]) if match else None
