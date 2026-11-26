"""
API Key authentication (tiêu chí 6).
Header X-API-Key phải trùng AGENT_API_KEY; thiếu hoặc sai → 401.
"""
import secrets

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(key: str | None = Security(api_key_header)) -> str:
    """Dependency cho FastAPI — dùng trong /ask: Depends(verify_api_key)."""
    # compare_digest: so sánh thời gian hằng, tránh timing attack
    if not key or not settings.agent_api_key or not secrets.compare_digest(key, settings.agent_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing API key",
                            headers={"WWW-Authenticate": "ApiKey"})
    return key
