from fastapi import Depends, Header, HTTPException, Request, status

from app.config import Settings


def require_api_key(request: Request, x_agent_api_key: str | None = Header(default=None)) -> str:
    settings: Settings = request.app.state.settings
    if x_agent_api_key != settings.app_api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_api_key")
    return x_agent_api_key


def require_ops_cookie(request: Request) -> str:
    settings: Settings = request.app.state.settings
    ops_api_key = request.cookies.get(settings.ops_cookie_name)
    if ops_api_key != settings.app_api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="ops_login_required")
    return ops_api_key


ApiKeyDependency = Depends(require_api_key)
