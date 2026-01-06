"""
TeleStream Server Configuration
Loads environment variables and provides type-safe settings.
"""

import os
import secrets
from functools import lru_cache
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # Telegram API credentials (required for Telegram operations)
    api_id: int = Field(default=0, description="Telegram API ID from my.telegram.org")
    api_hash: str = Field(default="", description="Telegram API Hash from my.telegram.org")
    
    # Server authentication
    api_secret_key: str = Field(
        default_factory=lambda: secrets.token_urlsafe(32),
        description="Secret key for API authentication"
    )
    webhook_secret: str = Field(
        default_factory=lambda: secrets.token_urlsafe(32),
        description="Secret for signing webhook payloads"
    )
    
    # Webhook configuration
    webhook_url: str = Field(
        default="http://localhost:8080/webhook",
        description="Client webhook URL for receiving events"
    )
    
    # Session encryption
    session_encryption_key: str = Field(
        default="",
        description="Base64-encoded 32-byte key for session encryption"
    )
    
    # Rate limiting
    rate_limit_per_minute: int = Field(default=60, description="API rate limit per minute")
    
    # Session storage path
    session_file: str = Field(default="session.encrypted", description="Encrypted session file path")
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
