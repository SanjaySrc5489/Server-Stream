"""
Authentication & Security for TeleStream Server
API key validation and rate limiting middleware.
"""

import hashlib
import hmac
import time
from collections import defaultdict
from datetime import datetime
from typing import Optional

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from config import get_settings


# Rate limiting storage (in production, use Redis)
_rate_limit_storage: dict[str, list[float]] = defaultdict(list)


api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_api_key(api_key: Optional[str] = Security(api_key_header)) -> str:
    """Validate API key from header."""
    settings = get_settings()
    
    if not api_key:
        raise HTTPException(status_code=401, detail="Missing API key")
    
    # Constant-time comparison to prevent timing attacks
    if not hmac.compare_digest(api_key, settings.api_secret_key):
        raise HTTPException(status_code=403, detail="Invalid API key")
    
    return api_key


def verify_webhook_signature(payload: str, signature: str) -> bool:
    """Verify HMAC-SHA256 signature on webhook payload."""
    settings = get_settings()
    expected = hmac.new(
        settings.webhook_secret.encode(),
        payload.encode(),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature, expected)


class RateLimiter:
    """Simple in-memory rate limiter."""
    
    def __init__(self, requests_per_minute: int = 60):
        self.requests_per_minute = requests_per_minute
        self.window_size = 60  # 1 minute
    
    def is_allowed(self, client_id: str) -> bool:
        """Check if request is allowed for client."""
        now = time.time()
        window_start = now - self.window_size
        
        # Clean old entries
        _rate_limit_storage[client_id] = [
            ts for ts in _rate_limit_storage[client_id] 
            if ts > window_start
        ]
        
        # Check limit
        if len(_rate_limit_storage[client_id]) >= self.requests_per_minute:
            return False
        
        # Record request
        _rate_limit_storage[client_id].append(now)
        return True
    
    def get_remaining(self, client_id: str) -> int:
        """Get remaining requests for client."""
        now = time.time()
        window_start = now - self.window_size
        
        current_count = len([
            ts for ts in _rate_limit_storage[client_id]
            if ts > window_start
        ])
        
        return max(0, self.requests_per_minute - current_count)


def rate_limit_dependency(request: Request):
    """FastAPI dependency for rate limiting."""
    settings = get_settings()
    limiter = RateLimiter(settings.rate_limit_per_minute)
    
    # Use IP or API key as client identifier
    client_id = request.client.host if request.client else "unknown"
    api_key = request.headers.get("X-API-Key")
    if api_key:
        client_id = hashlib.md5(api_key.encode()).hexdigest()[:12]
    
    if not limiter.is_allowed(client_id):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Try again later.",
            headers={"Retry-After": "60"}
        )
    
    return True
