from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass

from .constants import PERMISSIONS_BY_ROLE, Role
from .errors import PermissionDeniedError, ValidationError
from .models import UserSession


PBKDF2_ITERATIONS = 600_000


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    if len(password) < 8:
        raise ValidationError("رمز عبور باید حداقل ۸ نویسه باشد.")
    actual_salt = salt or os.urandom(32)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        actual_salt,
        PBKDF2_ITERATIONS,
    )
    return digest.hex(), actual_salt.hex()


def verify_password(password: str, expected_hash: str, salt_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    calculated, _ = hash_password(password, salt=salt)
    return hmac.compare_digest(calculated, expected_hash)


def check_permission(session: UserSession, permission: str) -> None:
    role = Role(session.role)
    if permission not in PERMISSIONS_BY_ROLE.get(role, set()):
        raise PermissionDeniedError()


def has_permission(session: UserSession, permission: str) -> bool:
    try:
        return permission in PERMISSIONS_BY_ROLE.get(Role(session.role), set())
    except ValueError:
        return False

