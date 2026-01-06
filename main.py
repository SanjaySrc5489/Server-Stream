"""
TeleStream Server - Main Application
FastAPI server for Telegram MTProto control with client-side streaming.

Run with: uvicorn main:app --reload --host 0.0.0.0 --port 8000
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from auth import get_api_key, rate_limit_dependency
from config import get_settings
from models import (
    ChatInfo,
    ClientCredentials,
    ErrorResponse,
    LoginOTPRequest,
    LoginPhoneRequest,
    LoginPhoneResponse,
    LoginResponse,
    MediaInfo,
    MessageQuery,
    SessionStatus,
    WebhookRegisterRequest,
    WebhookRegisterResponse,
)
from telegram_handler import telegram_handler
from webhook import webhook_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan - startup and shutdown events."""
    # Startup
    print("🚀 Starting TeleStream Server...")
    
    # Initialize webhook manager
    await webhook_manager.initialize()
    
    # Initialize Telegram handler and set callback
    is_authorized = await telegram_handler.initialize()
    
    if is_authorized:
        print("✅ Telegram session restored - ready to receive events")
        telegram_handler.set_media_callback(webhook_manager.send_event)
        
        # Start event listener in background
        asyncio.create_task(telegram_handler.run_forever())
    else:
        print("⚠️  No active session - login required via /login/phone")
    
    yield
    
    # Shutdown
    print("👋 Shutting down TeleStream Server...")
    await telegram_handler.disconnect()
    await webhook_manager.close()


app = FastAPI(
    title="TeleStream Server",
    description="Telegram MTProto control server with client-side streaming",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Health & Status Endpoints
# =============================================================================

@app.get("/", tags=["Health"])
async def root():
    """Health check endpoint."""
    return {"status": "ok", "service": "TeleStream Server", "version": "1.0.0"}


@app.get("/session/status", response_model=SessionStatus, tags=["Session"])
async def get_session_status(api_key: str = Depends(get_api_key)):
    """Get current Telegram session status."""
    status = await telegram_handler.get_session_status()
    return SessionStatus(**status)


# =============================================================================
# Login Endpoints
# =============================================================================

@app.post(
    "/login/phone",
    response_model=LoginPhoneResponse,
    tags=["Authentication"],
    responses={400: {"model": ErrorResponse}},
)
async def login_with_phone(
    request: LoginPhoneRequest,
    api_key: str = Depends(get_api_key),
):
    """
    Start login process with phone number.
    Returns phone_code_hash needed for OTP verification.
    """
    try:
        phone_code_hash = await telegram_handler.start_login(request.phone_number)
        return LoginPhoneResponse(
            success=True,
            phone_code_hash=phone_code_hash,
            message="OTP sent to your phone. Use /login/otp to complete login.",
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post(
    "/login/otp",
    response_model=LoginResponse,
    tags=["Authentication"],
    responses={400: {"model": ErrorResponse}},
)
async def verify_otp(
    request: LoginOTPRequest,
    api_key: str = Depends(get_api_key),
):
    """
    Complete login with OTP code.
    If 2FA is enabled, provide password in request.
    """
    try:
        result = await telegram_handler.complete_login(
            phone_number=request.phone_number,
            code=request.code,
            phone_code_hash=request.phone_code_hash,
            password=request.password,
        )
        
        # Setup media callback after successful login
        telegram_handler.set_media_callback(webhook_manager.send_event)
        
        # Start event listener
        asyncio.create_task(telegram_handler.run_forever())
        
        return LoginResponse(
            success=True,
            message="Login successful!",
            user_id=result["user_id"],
            username=result["username"],
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Login failed: {str(e)}")


# =============================================================================
# Client Credentials Endpoint
# =============================================================================

@app.get(
    "/credentials",
    response_model=ClientCredentials,
    tags=["Client"],
    dependencies=[Depends(rate_limit_dependency)],
    responses={
        401: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_client_credentials(
    api_key: str = Depends(get_api_key),
    expire_hours: int = Query(default=24, ge=1, le=168, description="Credential validity in hours"),
):
    """
    Get credentials for client-side streaming.
    
    ⚠️ **Security Warning**: The session_string is sensitive!
    Treat it like a password and transmit only over HTTPS.
    """
    try:
        creds = telegram_handler.get_credentials()
        return ClientCredentials(
            session_string=creds["session_string"],
            api_id=creds["api_id"],
            api_hash=creds["api_hash"],
            expires_at=datetime.utcnow() + timedelta(hours=expire_hours),
        )
    except ValueError:
        raise HTTPException(
            status_code=503,
            detail="No active session. Login required.",
        )


# =============================================================================
# Webhook Endpoints
# =============================================================================

@app.post(
    "/webhook/register",
    response_model=WebhookRegisterResponse,
    tags=["Webhooks"],
)
async def register_webhook(
    request: WebhookRegisterRequest,
    api_key: str = Depends(get_api_key),
):
    """Register a webhook URL to receive media events."""
    client = await webhook_manager.register_webhook(
        url=request.url,
        events=request.events,
    )
    return WebhookRegisterResponse(
        success=True,
        webhook_id=client.webhook_id,
        message=f"Webhook registered. Events: {', '.join(client.events)}",
    )


@app.delete("/webhook/{webhook_id}", tags=["Webhooks"])
async def unregister_webhook(
    webhook_id: str,
    api_key: str = Depends(get_api_key),
):
    """Unregister a webhook by ID."""
    if webhook_manager.unregister_webhook(webhook_id):
        return {"success": True, "message": "Webhook unregistered"}
    raise HTTPException(status_code=404, detail="Webhook not found")


@app.get("/webhooks", tags=["Webhooks"])
async def list_webhooks(api_key: str = Depends(get_api_key)):
    """List all registered webhooks."""
    return {
        "webhooks": [
            {
                "webhook_id": c.webhook_id,
                "url": c.url,
                "events": c.events,
                "last_success": c.last_success,
                "failure_count": c.failure_count,
            }
            for c in webhook_manager.clients.values()
        ]
    }


# =============================================================================
# Chat & Message Endpoints
# =============================================================================

@app.get(
    "/chats",
    response_model=list[ChatInfo],
    tags=["Telegram"],
    dependencies=[Depends(rate_limit_dependency)],
)
async def list_chats(
    api_key: str = Depends(get_api_key),
    limit: int = Query(default=50, ge=1, le=200),
):
    """List accessible chats and channels."""
    chats = await telegram_handler.get_chats(limit=limit)
    return [ChatInfo(**c) for c in chats]


@app.get(
    "/messages/{chat_id}",
    response_model=list[MediaInfo],
    tags=["Telegram"],
    dependencies=[Depends(rate_limit_dependency)],
)
async def get_messages(
    chat_id: int,
    api_key: str = Depends(get_api_key),
    limit: int = Query(default=20, ge=1, le=100),
    offset_id: int = Query(default=0),
    media_only: bool = Query(default=True),
):
    """Get messages with media from a chat."""
    messages = await telegram_handler.get_messages(
        chat_id=chat_id,
        limit=limit,
        offset_id=offset_id,
        media_only=media_only,
    )
    return messages


# =============================================================================
# Error Handlers
# =============================================================================

@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.detail, "code": exc.status_code},
    )


@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "detail": str(exc), "code": 500},
    )


# =============================================================================
# Run Server
# =============================================================================

if __name__ == "__main__":
    import uvicorn
    
    settings = get_settings()
    print(f"🔑 API Key: {settings.api_secret_key}")
    
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
    )
