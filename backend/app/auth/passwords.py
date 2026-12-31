"""Password hashing and policy.

Argon2id with argon2-cffi's defaults (above the OWASP minimum of 19 MiB, t=2, p=1). The
policy follows NIST SP 800-63B and OWASP ASVS 2.1: a length range and a blocklist, no
composition rules, which push users towards predictable patterns without adding strength.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LENGTH = 12
MAX_LENGTH = 128

_hasher = PasswordHasher()

# Verified against when the account does not exist, so a login for an unknown e-mail
# costs as much time as a wrong password and does not reveal which addresses exist.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")

# A short list of passwords that pass the length rule but appear at the top of breach
# corpora. A production deployment would add a k-anonymity breach check as well.
COMMON_PASSWORDS = frozenset(
    {
        "123456789012",
        "1234567890123",
        "password1234",
        "password12345",
        "passwordpassword",
        "qwertyuiop12",
        "qwertyuiopasdf",
        "iloveyou1234",
        "abc123456789",
        "111111111111",
        "000000000000",
        "aaaaaaaaaaaa",
        "letmein12345",
        "welcome12345",
        "administrator",
        "sifre1234567",
        "parola123456",
    }
)


class WeakPasswordError(ValueError):
    pass


def check_policy(password: str, email: str) -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPasswordError(f"password must be at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        raise WeakPasswordError(f"password must be at most {MAX_LENGTH} characters")
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS or len(set(password)) < 4:
        raise WeakPasswordError("password is too common")
    local_part = email.split("@", 1)[0].lower()
    if len(local_part) >= 4 and local_part in lowered:
        raise WeakPasswordError("password must not contain the e-mail address")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Constant-cost check; pass None for an unknown account."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
