"""Cryptographically Secure `scrypt` Password Hashing & RFC 7519 `HS256` JWT Auth (v6.0).

Security invariants:
- Passwords hashed with stdlib `hashlib.scrypt` (`N=16384, r=8, p=1`, 16-byte random salt)
  and bounded to `8..128` characters to prevent DoS via multi-megabyte password inputs.
- Constant-time `hmac.compare_digest` used for both password hashes and JWT signatures.
- No static fallback secret in source control: in enforced mode (`PERMIT_ENFORCE_RBAC=true`),
  `PERMIT_JWT_SECRET` MUST be set and `>= 32` characters (fails closed otherwise); in local
  dev mode, an ephemeral 256-bit secret is generated per process via `secrets.token_hex(32)`.
- Strictly enforces `alg == "HS256"` in the decoded JWT header (blocks `alg: none` attacks).
- Public self-registration (`/api/auth/register`) ALWAYS assigns `role = "applicant"`.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from typing import Any

from fastapi import Header, HTTPException

EMAIL_VALID_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}$")

_EPHEMERAL_DEV_SECRET = secrets.token_hex(32)

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str
    full_name: str
    studio_name: str
    role: str


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(token_part: str) -> bytes:
    pad = "=" * ((4 - (len(token_part) % 4)) % 4)
    return base64.urlsafe_b64decode((token_part + pad).encode("ascii"))


def _resolve_jwt_secret() -> bytes:
    enforce = os.environ.get("PERMIT_ENFORCE_RBAC", "false").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    configured = os.environ.get("PERMIT_JWT_SECRET", "").strip()
    if configured:
        if len(configured) < 32:
            raise HTTPException(
                status_code=503,
                detail="PERMIT_JWT_SECRET must be at least 32 characters long.",
            )
        return configured.encode("utf-8")
    if enforce:
        raise HTTPException(
            status_code=503,
            detail="PERMIT_ENFORCE_RBAC is enabled but PERMIT_JWT_SECRET is not configured.",
        )
    return _EPHEMERAL_DEV_SECRET.encode("utf-8")


def validate_email_and_password(email: str, password: str) -> str:
    norm_email = email.strip().lower()
    if len(norm_email) > 160 or not EMAIL_VALID_RE.match(norm_email):
        raise ValueError("Provide a valid email address.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if len(password) > 128:
        raise ValueError("Password must not exceed 128 characters.")
    return norm_email


def hash_password(password: str) -> str:
    if len(password) < 8 or len(password) > 128:
        raise ValueError("Password length must be between 8 and 128 characters.")
    salt = os.urandom(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    if not password or len(password) > 128:
        return False
    try:
        scheme, n_s, r_s, p_s, salt_hex, dk_hex = encoded_hash.split("$")
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        candidate = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(candidate, expected)
    except Exception:
        return False


def issue_jwt_token(user: AuthenticatedUser, ttl_seconds: int = 86400) -> str:
    secret = _resolve_jwt_secret()
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.user_id,
        "email": user.email,
        "name": user.full_name,
        "studio": user.studio_name,
        "role": user.role,
        "iat": now,
        "exp": now + max(60, ttl_seconds),
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def decode_and_verify_jwt(token: str) -> AuthenticatedUser:
    secret = _resolve_jwt_secret()
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Malformed JWT token.")

    h_b64, p_b64, s_b64 = parts
    try:
        header: dict[str, Any] = json.loads(_b64url_decode(h_b64).decode("utf-8"))
        if header.get("alg") != "HS256" or header.get("typ") != "JWT":
            raise HTTPException(status_code=401, detail="Unsupported JWT algorithm.")
        provided_sig = _b64url_decode(s_b64)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid JWT encoding.") from exc

    expected_sig = hmac.new(
        secret, f"{h_b64}.{p_b64}".encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid JWT signature.")

    try:
        payload: dict[str, Any] = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid JWT payload.") from exc

    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or time.time() >= float(exp):
        raise HTTPException(status_code=401, detail="JWT token has expired.")

    sub = str(payload.get("sub") or "").strip()
    email = str(payload.get("email") or "").strip()
    role = str(payload.get("role") or "").strip()
    if not sub or not email or not role:
        raise HTTPException(status_code=401, detail="JWT missing required claims.")

    return AuthenticatedUser(
        user_id=sub,
        email=email,
        full_name=str(payload.get("name") or ""),
        studio_name=str(payload.get("studio") or ""),
        role=role,
    )


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="Invalid Authorization Bearer header.")
    return parts[1].strip()


def require_authenticated_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> AuthenticatedUser:
    tok = _extract_bearer_token(authorization)
    if not tok:
        raise HTTPException(status_code=401, detail="Authentication required (Bearer JWT missing).")
    return decode_and_verify_jwt(tok)


def optional_authenticated_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> AuthenticatedUser | None:
    tok = _extract_bearer_token(authorization)
    if not tok:
        return None
    return decode_and_verify_jwt(tok)
