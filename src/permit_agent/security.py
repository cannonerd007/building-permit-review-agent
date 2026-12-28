"""Shared input-hardening helpers (path safety, CSV formula safety, upload limits)."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

# Application IDs become directory names and DB keys: allow a conservative charset only.
APPLICATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

MAX_PDF_UPLOAD_BYTES = 50 * 1024 * 1024  # PRD FR-1: up to 50 MB
MAX_DXF_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ZIP_UPLOAD_BYTES = 100 * 1024 * 1024

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def validate_application_id(value: str) -> str:
    """Return `value` if it is a safe identifier, else raise ValueError (blocks `../`, `/`, `\\`)."""
    if (
        not isinstance(value, str)
        or not APPLICATION_ID_RE.match(value)
        or ".." in value
    ):
        raise ValueError(
            "Invalid application_id: use 1-64 characters from A-Z a-z 0-9 . _ - "
            "(must start with a letter or digit; path separators are not allowed)."
        )
    return value


def resolve_child_dir(root: Path, name: str) -> Path:
    """Return `root/name` after proving it cannot escape `root` (defense in depth)."""
    validate_application_id(name)
    root_resolved = root.resolve()
    child = (root_resolved / name).resolve()
    if child.parent != root_resolved:
        raise ValueError("Resolved path escapes the uploads directory.")
    return child


def csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formula injection (OWASP CSV Injection) for string cells."""
    if isinstance(value, str) and value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value
