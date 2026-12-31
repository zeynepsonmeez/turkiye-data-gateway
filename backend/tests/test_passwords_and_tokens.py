import pytest

from app.auth.passwords import WeakPasswordError, check_policy, hash_password, verify_password
from app.auth.tokens import is_session_token, new_api_key, new_session_token, sha256, split_api_key


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("short-pass", "at least 12"),
        ("x" * 129, "at most 128"),
        ("password1234", "too common"),
        ("PASSWORD1234", "too common"),
        ("abababababab", "too common"),  # fewer than four distinct characters
        ("zeynep-2027-spring", "e-mail"),
    ],
)
def test_policy_rejects_weak_passwords(password: str, reason: str) -> None:
    with pytest.raises(WeakPasswordError, match=reason):
        check_policy(password, "zeynep@example.com")


@pytest.mark.parametrize(
    "password",
    ["correct horse battery staple", "kırmızı-elma-2027", "a" * 3 + "bcd" + "e" * 10],
)
def test_policy_accepts_long_passphrases_without_composition_rules(password: str) -> None:
    check_policy(password, "zeynep@example.com")


def test_password_hashes_are_argon2id_and_salted() -> None:
    a, b = (
        hash_password("correct horse battery staple"),
        hash_password("correct horse battery staple"),
    )

    assert a.startswith("$argon2id$")
    assert a != b
    assert verify_password(a, "correct horse battery staple")
    assert not verify_password(a, "correct horse battery stapler")


def test_unknown_account_never_verifies() -> None:
    assert not verify_password(None, "timing-equaliser-not-a-real-password")
    assert not verify_password("not-a-hash", "anything")


def test_session_tokens_are_random_and_well_formed() -> None:
    tokens = {new_session_token() for _ in range(100)}

    assert len(tokens) == 100
    assert all(is_session_token(t) for t in tokens)
    assert not is_session_token("tdgs_short")
    assert not is_session_token("Bearer " + next(iter(tokens)))


def test_api_keys_store_only_a_hash() -> None:
    key = new_api_key()

    prefix, secret = split_api_key(key.plaintext)
    assert prefix == key.prefix
    assert key.secret_hash == sha256(secret)
    assert secret not in key.secret_hash


@pytest.mark.parametrize(
    "value",
    ["", "tdg_", "tdg_1234567_" + "a" * 43, "tdg_1234567g_" + "a" * 43, "tdgs_" + "a" * 43],
)
def test_malformed_api_keys_are_refused(value: str) -> None:
    assert split_api_key(value) is None
