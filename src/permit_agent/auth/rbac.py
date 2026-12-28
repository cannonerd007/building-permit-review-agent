"""Role-Based Access Control (RBAC) for Municipal Staff vs. Public Applicants.

Protects authoritative examiner mutations (finding overrides, letter edits, sign-off,
311/PRA sign-off, and supervisor policy tools) from unauthorized public/applicant roles.

Modes:
- Always rejects (`403 Forbidden`) when `X-Permit-Role` explicitly declares a role outside
  `allowed_roles` (e.g., `X-Permit-Role: applicant` calling `/sign-off`).
- When `PERMIT_ENFORCE_RBAC=true`, requires an explicit `X-Permit-Role` header (and optional
  `X-Permit-API-Key` matching `PERMIT_STAFF_API_KEY`).
- When `PERMIT_ENFORCE_RBAC=false` (default local dev/CI mode) and `X-Permit-Role` is omitted,
  defaults to `"examiner"` so existing local browser and test sessions run with zero friction.
"""

from __future__ import annotations

from enum import Enum
import hmac
import os
from typing import Callable

from fastapi import Header, HTTPException

from permit_agent.auth.jwt_auth import decode_and_verify_jwt


class MunicipalRole(str, Enum):
    APPLICANT = "applicant"
    PERMIT_TECH = "permit_tech"
    EXAMINER = "examiner"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


def require_municipal_role(*allowed: MunicipalRole) -> Callable[..., MunicipalRole]:
    allowed_set = set(allowed)
    allowed_values = sorted(r.value for r in allowed_set)

    def _dependency(
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_permit_role: str | None = Header(default=None, alias="X-Permit-Role"),
        x_permit_api_key: str | None = Header(default=None, alias="X-Permit-API-Key"),
    ) -> MunicipalRole:
        # 1. Signed Bearer JWT takes precedence when provided (works in both dev & enforced modes)
        if authorization and authorization.strip():
            parts = authorization.strip().split(" ", 1)
            if len(parts) != 2 or parts[0].lower() != "bearer":
                raise HTTPException(status_code=401, detail="Invalid Authorization Bearer header.")
            jwt_user = decode_and_verify_jwt(parts[1])
            try:
                jwt_role = MunicipalRole(jwt_user.role.lower())
            except ValueError as exc:
                raise HTTPException(status_code=403, detail="Invalid role claim in JWT.") from exc
            if jwt_role not in allowed_set and jwt_role != MunicipalRole.ADMIN:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"Role '{jwt_role.value}' is not authorized for this municipal staff action. "
                        f"Required role: {allowed_values}."
                    ),
                )
            return jwt_role

        enforce = os.environ.get("PERMIT_ENFORCE_RBAC", "false").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        expected_key = os.environ.get("PERMIT_STAFF_API_KEY", "").strip()

        if enforce and not expected_key:
            # Fail closed: a bare role header is self-asserted and must never grant access.
            raise HTTPException(
                status_code=503,
                detail="PERMIT_ENFORCE_RBAC is enabled but PERMIT_STAFF_API_KEY is not configured.",
            )
        if enforce:
            provided = (x_permit_api_key or "").strip()
            if not provided or not hmac.compare_digest(provided, expected_key):
                raise HTTPException(
                    status_code=401,
                    detail="Missing or invalid X-Permit-API-Key for protected municipal staff endpoint.",
                )

        if x_permit_role is None or not x_permit_role.strip():
            if enforce:
                raise HTTPException(
                    status_code=401,
                    detail=f"X-Permit-Role header required (allowed: {allowed_values}).",
                )
            default_role = (
                MunicipalRole.EXAMINER
                if MunicipalRole.EXAMINER in allowed_set
                else sorted(allowed_set, key=lambda r: r.value)[0]
            )
            return default_role

        normalized = x_permit_role.strip().lower()
        try:
            role = MunicipalRole(normalized)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid X-Permit-Role '{x_permit_role}'. Valid roles: {[r.value for r in MunicipalRole]}",
            ) from exc

        if role not in allowed_set and role != MunicipalRole.ADMIN:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Role '{role.value}' is not authorized for this municipal staff action. "
                    f"Required role: {allowed_values}."
                ),
            )
        return role

    return _dependency
