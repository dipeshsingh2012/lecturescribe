"""
Password Authentication Utilities (Zero-Dependency Python Stdlib)
-----------------------------------------------------------------
Provides scrypt password hashing, constant-time verification, and
username/email/password validation for LectureScribe's local login flow.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Tuple

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16

MIN_USERNAME_LEN = 3
MAX_USERNAME_LEN = 32
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128

_ALLOWED_USERNAME_PUNCT = frozenset({"_", "-", "."})
# Precomputed dummy hash used during constant-time login checks for unknown users
_DUMMY_HASH = (
    "scrypt$16384$8$1$"
    "000102030405060708090a0b0c0d0e0f$"
    "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
)


def validate_username(raw_username: str) -> Tuple[str, str]:
    """
    Validate and normalize a username.
    Returns (cleaned_username, error_message). Empty error_message means valid.
    """
    username = (raw_username or "").strip()
    if len(username) < MIN_USERNAME_LEN or len(username) > MAX_USERNAME_LEN:
        return "", f"Username must be between {MIN_USERNAME_LEN} and {MAX_USERNAME_LEN} characters."
    if not username[0].isalnum():
        return "", "Username must start with a letter or number."
    if any(not (ch.isalnum() or ch in _ALLOWED_USERNAME_PUNCT) for ch in username):
        return "", "Username may only contain letters, numbers, '_', '-', and '.'."
    return username, ""


def validate_email(raw_email: str) -> Tuple[str, str]:
    """Validate and lowercase an email address without regexes."""
    email = (raw_email or "").strip().lower()
    if not email or len(email) > 254 or any(ch.isspace() for ch in email):
        return "", "Please enter a valid email address."
    local, sep, domain = email.partition("@")
    if not sep or not local or not domain or "@" in domain or "." not in domain:
        return "", "Please enter a valid email address."
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return "", "Please enter a valid email address."
    return email, ""


def validate_password(raw_password: str) -> str:
    """Return an error message if raw_password fails length constraints, else empty string."""
    pwd = raw_password or ""
    if len(pwd) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters long."
    if len(pwd) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters long."
    return ""


def hash_password(password: str) -> str:
    """Hash a plaintext password using stdlib scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(SALT_BYTES)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n_val = int(parts[1])
        r_val = int(parts[2])
        p_val = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except (ValueError, TypeError):
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n_val,
        r=r_val,
        p=p_val,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def dummy_verify_password(password: str) -> None:
    """Run an scrypt derivation against a dummy hash to equalize timing on unknown accounts."""
    verify_password(password or "dummy", _DUMMY_HASH)
