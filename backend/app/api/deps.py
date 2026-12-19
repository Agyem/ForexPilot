from __future__ import annotations

from fastapi import Header, HTTPException, status

from app.core.config import Settings, get_settings
from app.services.engine import AutonomousEngine

_engine: AutonomousEngine | None = None


def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    settings = get_settings()
    if x_api_key != settings.api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid API key")


def require_admin(x_admin_api_key: str | None = Header(default=None, alias="X-Admin-API-Key")) -> None:
    settings: Settings = get_settings()
    if x_admin_api_key != settings.admin_api_key:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin authorization required")


def get_engine() -> AutonomousEngine:
    global _engine
    if _engine is None:
        _engine = AutonomousEngine()
    return _engine


def set_engine(engine: AutonomousEngine | None) -> None:
    global _engine
    _engine = engine
