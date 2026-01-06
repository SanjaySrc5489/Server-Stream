"""
Pydantic Models for TeleStream Server
Defines request/response schemas for the API.
"""

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class MediaType(str, Enum):
    """Supported media types from Telegram."""
    VIDEO = "video"
    DOCUMENT = "document"
    PHOTO = "photo"
    AUDIO = "audio"
    VOICE = "voice"
    VIDEO_NOTE = "video_note"
    ANIMATION = "animation"


class LoginPhoneRequest(BaseModel):
    """Request to start phone login."""
    phone_number: str = Field(..., description="Phone number with country code, e.g., +1234567890")


class LoginPhoneResponse(BaseModel):
    """Response after sending OTP."""
    success: bool
    phone_code_hash: str = Field(..., description="Hash required for OTP verification")
    message: str


class LoginOTPRequest(BaseModel):
    """Request to verify OTP."""
    phone_number: str
    phone_code_hash: str
    code: str = Field(..., description="OTP code received via SMS/Telegram")
    password: Optional[str] = Field(None, description="2FA password if enabled")


class LoginResponse(BaseModel):
    """Response after successful login."""
    success: bool
    message: str
    user_id: Optional[int] = None
    username: Optional[str] = None


class SessionStatus(BaseModel):
    """Current session status."""
    is_active: bool
    user_id: Optional[int] = None
    username: Optional[str] = None
    phone: Optional[str] = None


class ClientCredentials(BaseModel):
    """Credentials for client-side streaming."""
    session_string: str = Field(..., description="StringSession for MTProto connection")
    api_id: int
    api_hash: str
    expires_at: Optional[datetime] = None


class MediaInfo(BaseModel):
    """Media metadata extracted from messages."""
    message_id: int
    chat_id: int
    chat_title: Optional[str] = None
    media_type: MediaType
    file_id: Optional[str] = None
    file_size: Optional[int] = None
    duration: Optional[float] = None  # seconds
    width: Optional[int] = None
    height: Optional[int] = None
    mime_type: Optional[str] = None
    file_name: Optional[str] = None
    thumbnail_file_id: Optional[str] = None
    caption: Optional[str] = None
    date: datetime


class WebhookEvent(BaseModel):
    """Webhook payload sent to client."""
    event_type: str = "new_media"
    timestamp: datetime
    media: MediaInfo
    signature: Optional[str] = None  # HMAC signature


class WebhookRegisterRequest(BaseModel):
    """Request to register a webhook URL."""
    url: str = Field(..., description="HTTPS URL to receive webhook events")
    events: list[str] = Field(default=["new_media"], description="Event types to subscribe to")


class WebhookRegisterResponse(BaseModel):
    """Response after webhook registration."""
    success: bool
    webhook_id: str
    message: str


class ChatInfo(BaseModel):
    """Basic chat/channel information."""
    chat_id: int
    title: str
    chat_type: str  # 'user', 'group', 'supergroup', 'channel'
    username: Optional[str] = None
    members_count: Optional[int] = None


class MessageQuery(BaseModel):
    """Query parameters for fetching messages."""
    limit: int = Field(default=20, ge=1, le=100)
    offset_id: int = Field(default=0, description="Message ID to start from")
    media_only: bool = Field(default=True, description="Only return messages with media")


class ErrorResponse(BaseModel):
    """Standard error response."""
    error: str
    detail: Optional[str] = None
    code: int
