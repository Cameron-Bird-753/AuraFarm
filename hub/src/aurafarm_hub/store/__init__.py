"""SQLite storage with versioned migrations."""

from aurafarm_hub.store.auth import Role, User, normalize_username
from aurafarm_hub.store.cases import Case, CaseStatus
from aurafarm_hub.store.store import (
    HISTORY_LIMIT,
    HealthEvent,
    LastAdminError,
    Store,
    StoreError,
    UserExistsError,
)

__all__ = [
    "HISTORY_LIMIT",
    "Case",
    "CaseStatus",
    "HealthEvent",
    "LastAdminError",
    "Role",
    "Store",
    "StoreError",
    "User",
    "UserExistsError",
    "normalize_username",
]
