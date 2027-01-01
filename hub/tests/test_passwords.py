"""Tests for the password hashes (``docs/architecture/auth-spec.md`` section 3)."""

from __future__ import annotations

import base64

import pytest
from aurafarm_hub.auth.passwords import DUMMY_HASH, hash_password, is_hash, verify_password

PASSWORD = "correct horse battery"


@pytest.fixture(scope="module")
def stored() -> str:
    return hash_password(PASSWORD)


def test_the_stored_format(stored: str) -> None:
    scheme, n, r, p, salt, key = stored.split("$")

    assert (scheme, n, r, p) == ("scrypt", "32768", "8", "3")
    assert len(base64.b64decode(salt)) == 16
    assert len(base64.b64decode(key)) == 32
    assert PASSWORD not in stored
    assert is_hash(stored)


def test_the_salt_is_random(stored: str) -> None:
    assert hash_password(PASSWORD) != stored


def test_verify(stored: str) -> None:
    assert verify_password(PASSWORD, stored)
    assert not verify_password(PASSWORD + " ", stored)
    assert not verify_password("", stored)
    assert not verify_password(PASSWORD, DUMMY_HASH)


def test_verify_is_false_for_malformed_text_and_other_parameters(stored: str) -> None:
    _, _, _, _, salt, key = stored.split("$")
    for bad in (
        "",
        "scrypt",
        PASSWORD,
        f"scrypt$16384$8$3${salt}${key}",
        f"scrypt$32768$8$1${salt}${key}",
        f"scrypt$032768$8$3${salt}${key}",
        f"bcrypt$32768$8$3${salt}${key}",
        f"scrypt$32768$8$3${salt}",
        f"scrypt$32768$8$3${salt}${key}$x",
        f"scrypt$32768$8$3${salt}$",
        f"scrypt$32768$8$3$AAAA${key}",
        f"scrypt$32768$8$3${salt}$!{key}",
        f"scrypt$32768$8$3${salt}${key}é",
    ):
        assert not verify_password(PASSWORD, bad)
        assert not is_hash(bad)


@pytest.mark.parametrize("length", [0, 11, 129])
def test_a_password_of_the_wrong_length_is_refused_without_echo(length: int) -> None:
    with pytest.raises(ValueError, match="12 to 128") as error:
        hash_password("q" * length)
    assert "qq" not in str(error.value)


@pytest.mark.parametrize("password", ["q" * 12, "q" * 128, "  spaces stay  ", "pässwörter €€"])
def test_any_text_of_the_right_length_works(password: str) -> None:
    hashed = hash_password(password)

    assert verify_password(password, hashed)
    assert not verify_password(password.strip() + "x", hashed)


def test_a_surrogate_pair_is_the_character_it_stands_for() -> None:
    joined, pair = "made-up \U0001f511 key", "made-up \ud83d\udd11 key"

    assert verify_password(joined, hash_password(pair))
    assert verify_password(pair, hash_password(joined))


@pytest.mark.parametrize("lone", ["\ud83d", "\udd11", "\udd11\ud83d"])
def test_a_lone_surrogate_is_refused(lone: str, stored: str) -> None:
    with pytest.raises(ValueError, match="not valid text") as error:
        hash_password("made-up key " + lone)
    assert "made-up" not in str(error.value)
    assert not verify_password(PASSWORD + lone, stored)


def test_composed_and_decomposed_text_are_the_same_password() -> None:
    composed, decomposed = "gr\u00fc\u00dfe aus k\u00f6ln", "gru\u0308\u00dfe aus ko\u0308ln"
    assert composed != decomposed

    assert verify_password(decomposed, hash_password(composed))
    assert verify_password(composed, hash_password(decomposed))


def test_the_length_is_counted_after_normalising() -> None:
    with pytest.raises(ValueError, match="12 to 128"):
        hash_password("a\u0308" * 11)
    assert is_hash(hash_password("a\u0308" * 128))
