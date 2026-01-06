"""
Webhook System for TeleStream Server
Handles forwarding media events to registered clients.
"""

import asyncio
import hashlib
import hmac
import json
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field

import httpx

from config import get_settings
from models import MediaInfo, WebhookEvent


@dataclass
class WebhookClient:
    """Registered webhook client."""
    webhook_id: str
    url: str
    events: list[str] = field(default_factory=lambda: ["new_media"])
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_success: Optional[datetime] = None
    failure_count: int = 0


class WebhookManager:
    """Manages webhook registrations and event delivery."""
    
    def __init__(self):
        self.settings = get_settings()
        self.clients: dict[str, WebhookClient] = {}
        self._http_client: Optional[httpx.AsyncClient] = None
        self._retry_delays = [1, 2, 4, 8, 16]  # Exponential backoff
        
    async def initialize(self):
        """Initialize HTTP client."""
        self._http_client = httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
        )
        
        # Register default webhook from config if set
        if self.settings.webhook_url:
            await self.register_webhook(
                url=self.settings.webhook_url,
                events=["new_media"],
            )
    
    def _generate_signature(self, payload: str) -> str:
        """Generate HMAC-SHA256 signature for payload."""
        return hmac.new(
            self.settings.webhook_secret.encode(),
            payload.encode(),
            hashlib.sha256
        ).hexdigest()
    
    def _generate_webhook_id(self, url: str) -> str:
        """Generate unique webhook ID from URL."""
        return hashlib.md5(url.encode()).hexdigest()[:12]
    
    async def register_webhook(
        self, 
        url: str, 
        events: list[str] = None
    ) -> WebhookClient:
        """Register a new webhook client."""
        webhook_id = self._generate_webhook_id(url)
        
        client = WebhookClient(
            webhook_id=webhook_id,
            url=url,
            events=events or ["new_media"],
        )
        
        self.clients[webhook_id] = client
        return client
    
    def unregister_webhook(self, webhook_id: str) -> bool:
        """Unregister a webhook client."""
        if webhook_id in self.clients:
            del self.clients[webhook_id]
            return True
        return False
    
    async def send_event(self, media_info: MediaInfo):
        """Send media event to all registered webhooks."""
        event = WebhookEvent(
            event_type="new_media",
            timestamp=datetime.utcnow(),
            media=media_info,
        )
        
        # Prepare payload
        payload_dict = event.model_dump(mode='json')
        payload_json = json.dumps(payload_dict, default=str)
        
        # Add signature
        signature = self._generate_signature(payload_json)
        payload_dict["signature"] = signature
        
        # Send to all clients
        tasks = []
        for client in self.clients.values():
            if "new_media" in client.events:
                tasks.append(self._deliver_webhook(client, payload_dict))
        
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    
    async def _deliver_webhook(
        self, 
        client: WebhookClient, 
        payload: dict,
        attempt: int = 0
    ):
        """Deliver webhook with retry logic."""
        if not self._http_client:
            return
            
        try:
            response = await self._http_client.post(
                client.url,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": payload.get("signature", ""),
                    "X-Webhook-ID": client.webhook_id,
                }
            )
            
            if response.status_code == 200:
                client.last_success = datetime.utcnow()
                client.failure_count = 0
            else:
                raise Exception(f"Webhook returned {response.status_code}")
                
        except Exception as e:
            client.failure_count += 1
            
            # Retry with exponential backoff
            if attempt < len(self._retry_delays):
                delay = self._retry_delays[attempt]
                await asyncio.sleep(delay)
                await self._deliver_webhook(client, payload, attempt + 1)
    
    async def close(self):
        """Close HTTP client."""
        if self._http_client:
            await self._http_client.aclose()


# Global webhook manager instance
webhook_manager = WebhookManager()
