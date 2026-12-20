"""Municipal Role-Based Access Control (RBAC) Guardrails."""

from permit_agent.auth.rbac import (
    MunicipalRole,
    require_municipal_role,
)

__all__ = ["MunicipalRole", "require_municipal_role"]
