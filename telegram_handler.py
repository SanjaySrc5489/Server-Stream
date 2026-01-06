"""
Telegram Handler for TeleStream Server
Manages Telethon client, session, and event handling.
"""

import asyncio
import base64
import hashlib
import os
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from cryptography.fernet import Fernet
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import (
    DocumentAttributeVideo,
    DocumentAttributeFilename,
    DocumentAttributeAudio,
    MessageMediaDocument,
    MessageMediaPhoto,
    Channel,
    Chat,
    User,
)

from config import get_settings
from models import MediaInfo, MediaType


class TelegramHandler:
    """Handles Telegram MTProto connection and events."""
    
    def __init__(self):
        self.settings = get_settings()
        self.client: Optional[TelegramClient] = None
        self._session_string: Optional[str] = None
        self._phone_code_hash: Optional[str] = None
        self._media_callback: Optional[Callable] = None
        self._is_authorized = False
        
    def _get_encryption_key(self) -> bytes:
        """Get or generate encryption key for session storage."""
        key = self.settings.session_encryption_key
        if key:
            return base64.urlsafe_b64decode(key)
        # Generate key from API credentials as fallback
        combined = f"{self.settings.api_id}:{self.settings.api_hash}"
        return base64.urlsafe_b64encode(hashlib.sha256(combined.encode()).digest())
    
    def _encrypt_session(self, session_string: str) -> bytes:
        """Encrypt session string for storage."""
        fernet = Fernet(self._get_encryption_key())
        return fernet.encrypt(session_string.encode())
    
    def _decrypt_session(self, encrypted: bytes) -> str:
        """Decrypt stored session string."""
        fernet = Fernet(self._get_encryption_key())
        return fernet.decrypt(encrypted).decode()
    
    def _save_session(self, session_string: str):
        """Save encrypted session to file."""
        encrypted = self._encrypt_session(session_string)
        Path(self.settings.session_file).write_bytes(encrypted)
        self._session_string = session_string
    
    def _load_session(self) -> Optional[str]:
        """Load session from encrypted file."""
        session_path = Path(self.settings.session_file)
        if session_path.exists():
            try:
                encrypted = session_path.read_bytes()
                return self._decrypt_session(encrypted)
            except Exception:
                return None
        return None
    
    async def initialize(self):
        """Initialize Telegram client with existing session if available."""
        session_string = self._load_session()
        session = StringSession(session_string) if session_string else StringSession()
        
        self.client = TelegramClient(
            session,
            self.settings.api_id,
            self.settings.api_hash,
        )
        
        await self.client.connect()
        self._is_authorized = await self.client.is_user_authorized()
        
        if self._is_authorized:
            self._session_string = self.client.session.save()
            self._setup_event_handlers()
            
        return self._is_authorized
    
    async def start_login(self, phone_number: str) -> str:
        """Start login process with phone number. Returns phone_code_hash."""
        if not self.client:
            await self.initialize()
            
        result = await self.client.send_code_request(phone_number)
        self._phone_code_hash = result.phone_code_hash
        return self._phone_code_hash
    
    async def complete_login(
        self, 
        phone_number: str, 
        code: str, 
        phone_code_hash: str,
        password: Optional[str] = None
    ) -> dict:
        """Complete login with OTP code."""
        try:
            await self.client.sign_in(
                phone=phone_number,
                code=code,
                phone_code_hash=phone_code_hash
            )
        except Exception as e:
            if "Two-steps verification" in str(e) or "password" in str(e).lower():
                if not password:
                    raise ValueError("2FA is enabled. Please provide password.")
                await self.client.sign_in(password=password)
            else:
                raise
        
        # Save session after successful login
        self._session_string = self.client.session.save()
        self._save_session(self._session_string)
        self._is_authorized = True
        
        # Setup event handlers
        self._setup_event_handlers()
        
        # Get user info
        me = await self.client.get_me()
        return {
            "user_id": me.id,
            "username": me.username,
            "phone": me.phone,
        }
    
    def _setup_event_handlers(self):
        """Setup Telethon event handlers for new messages."""
        
        @self.client.on(events.NewMessage)
        async def on_new_message(event):
            """Handle new messages with media."""
            message = event.message
            
            # Skip messages without media
            if not message.media:
                return
                
            media_info = await self._extract_media_info(message)
            if media_info and self._media_callback:
                await self._media_callback(media_info)
    
    async def _extract_media_info(self, message) -> Optional[MediaInfo]:
        """Extract media metadata from a message."""
        media = message.media
        chat = await message.get_chat()
        
        # Determine chat title
        if isinstance(chat, (Channel, Chat)):
            chat_title = chat.title
        elif isinstance(chat, User):
            chat_title = f"{chat.first_name or ''} {chat.last_name or ''}".strip()
        else:
            chat_title = None
        
        # Handle different media types
        if isinstance(media, MessageMediaDocument):
            doc = media.document
            if not doc:
                return None
                
            # Determine media type and extract attributes
            media_type = MediaType.DOCUMENT
            duration = None
            width = None
            height = None
            file_name = None
            
            for attr in doc.attributes:
                if isinstance(attr, DocumentAttributeVideo):
                    media_type = MediaType.VIDEO
                    duration = attr.duration
                    width = attr.w
                    height = attr.h
                elif isinstance(attr, DocumentAttributeFilename):
                    file_name = attr.file_name
                elif isinstance(attr, DocumentAttributeAudio):
                    media_type = MediaType.AUDIO if not attr.voice else MediaType.VOICE
                    duration = attr.duration
            
            # Check for animation/GIF
            if doc.mime_type == "video/mp4" and hasattr(media, 'gif') and media.gif:
                media_type = MediaType.ANIMATION
            
            return MediaInfo(
                message_id=message.id,
                chat_id=message.chat_id,
                chat_title=chat_title,
                media_type=media_type,
                file_id=str(doc.id),
                file_size=doc.size,
                duration=duration,
                width=width,
                height=height,
                mime_type=doc.mime_type,
                file_name=file_name,
                caption=message.text,
                date=message.date,
            )
            
        elif isinstance(media, MessageMediaPhoto):
            photo = media.photo
            if not photo:
                return None
                
            # Get largest photo size
            largest = max(photo.sizes, key=lambda s: getattr(s, 'size', 0) if hasattr(s, 'size') else 0)
            
            return MediaInfo(
                message_id=message.id,
                chat_id=message.chat_id,
                chat_title=chat_title,
                media_type=MediaType.PHOTO,
                file_id=str(photo.id),
                file_size=getattr(largest, 'size', None),
                width=getattr(largest, 'w', None),
                height=getattr(largest, 'h', None),
                mime_type="image/jpeg",
                caption=message.text,
                date=message.date,
            )
        
        return None
    
    def set_media_callback(self, callback: Callable):
        """Set callback for new media events."""
        self._media_callback = callback
    
    async def get_session_status(self) -> dict:
        """Get current session status."""
        if not self.client or not self._is_authorized:
            return {"is_active": False}
            
        try:
            me = await self.client.get_me()
            return {
                "is_active": True,
                "user_id": me.id,
                "username": me.username,
                "phone": me.phone,
            }
        except Exception:
            return {"is_active": False}
    
    def get_credentials(self) -> dict:
        """Get credentials for client-side streaming."""
        if not self._session_string:
            raise ValueError("No active session")
            
        return {
            "session_string": self._session_string,
            "api_id": self.settings.api_id,
            "api_hash": self.settings.api_hash,
        }
    
    async def get_chats(self, limit: int = 50) -> list[dict]:
        """List accessible chats/channels."""
        if not self.client or not self._is_authorized:
            return []
            
        chats = []
        async for dialog in self.client.iter_dialogs(limit=limit):
            entity = dialog.entity
            
            if isinstance(entity, Channel):
                chat_type = "channel" if entity.broadcast else "supergroup"
            elif isinstance(entity, Chat):
                chat_type = "group"
            elif isinstance(entity, User):
                chat_type = "user"
            else:
                chat_type = "unknown"
            
            chats.append({
                "chat_id": dialog.id,
                "title": dialog.title or dialog.name,
                "chat_type": chat_type,
                "username": getattr(entity, 'username', None),
            })
        
        return chats
    
    async def get_messages(
        self, 
        chat_id: int, 
        limit: int = 20, 
        offset_id: int = 0,
        media_only: bool = True
    ) -> list[MediaInfo]:
        """Get messages from a chat."""
        if not self.client or not self._is_authorized:
            return []
            
        messages = []
        async for message in self.client.iter_messages(
            chat_id,
            limit=limit,
            offset_id=offset_id,
        ):
            if media_only and not message.media:
                continue
                
            media_info = await self._extract_media_info(message)
            if media_info:
                messages.append(media_info)
        
        return messages
    
    async def disconnect(self):
        """Disconnect the Telegram client."""
        if self.client:
            await self.client.disconnect()
    
    async def run_forever(self):
        """Run client event loop (for listening to events)."""
        if self.client and self._is_authorized:
            await self.client.run_until_disconnected()


# Global handler instance
telegram_handler = TelegramHandler()
