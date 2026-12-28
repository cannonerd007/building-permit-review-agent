"""Municipal Authentication, JWT Multi-Tenant Accounts, RBAC & Rate Limiting."""

from permit_agent.auth.jwt_auth import (
    AuthenticatedUser,
    decode_and_verify_jwt,
    hash_password,
    issue_jwt_token,
    optional_authenticated_user,
    require_authenticated_user,
    validate_email_and_password,
    verify_password,
)
from permit_agent.auth.rate_limit import (
    SlidingWindowRateLimiter,
    build_rate_limit_dependency,
)
from permit_agent.auth.rbac import MunicipalRole, require_municipal_role

__all__ = [
    "AuthenticatedUser",
    "MunicipalRole",
    "SlidingWindowRateLimiter",
    "build_rate_limit_dependency",
    "decode_and_verify_jwt",
    "hash_password",
    "issue_jwt_token",
    "optional_authenticated_user",
    "require_authenticated_user",
    "require_municipal_role",
    "validate_email_and_password",
    "verify_password",
]
