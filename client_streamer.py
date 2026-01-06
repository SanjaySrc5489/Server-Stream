"""
TeleStream Client - Local Video Streamer
Fetches credentials from server and streams video directly from Telegram CDN

Usage: python client_streamer.py
Streams at: http://localhost:7596/stream/{chat_id}/{message_id}
"""

import asyncio
import re
from pathlib import Path
from typing import Optional

import httpx
from aiohttp import web
from telethon import TelegramClient
from telethon.sessions import StringSession

# Configuration
SERVER_URL = "http://localhost:8000"
API_KEY = "telestream_secret_key_change_me"
CLIENT_PORT = 7596

# Global Telegram client
tg_client: Optional[TelegramClient] = None


async def get_credentials():
    """Fetch credentials from TeleStream server."""
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{SERVER_URL}/credentials",
            headers={"X-API-Key": API_KEY}
        )
        if response.status_code != 200:
            raise Exception(f"Failed to get credentials: {response.text}")
        return response.json()


async def initialize_telegram():
    """Initialize Telegram client with server credentials."""
    global tg_client
    
    print("🔑 Fetching credentials from server...")
    creds = await get_credentials()
    
    print("📱 Connecting to Telegram...")
    tg_client = TelegramClient(
        StringSession(creds["session_string"]),
        creds["api_id"],
        creds["api_hash"]
    )
    await tg_client.connect()
    
    me = await tg_client.get_me()
    print(f"✅ Connected as: {me.first_name} (@{me.username})")


def parse_range_header(range_header: str, file_size: int) -> tuple[int, int]:
    """Parse Range header and return start, end bytes."""
    if not range_header:
        return 0, file_size - 1
    
    match = re.match(r'bytes=(\d*)-(\d*)', range_header)
    if not match:
        return 0, file_size - 1
    
    start = int(match.group(1)) if match.group(1) else 0
    end = int(match.group(2)) if match.group(2) else file_size - 1
    
    # Limit chunk size to 2MB for smoother streaming
    chunk_limit = 2 * 1024 * 1024
    if end - start + 1 > chunk_limit:
        end = start + chunk_limit - 1
    
    return start, min(end, file_size - 1)


async def stream_video(request: web.Request) -> web.StreamResponse:
    """Stream video from Telegram."""
    chat_id = int(request.match_info['chat_id'])
    message_id = int(request.match_info['message_id'])
    
    print(f"📥 Stream request: chat={chat_id}, msg={message_id}")
    
    try:
        # Get the message
        message = await tg_client.get_messages(chat_id, ids=message_id)
        if not message or not message.media:
            return web.Response(status=404, text="Media not found")
        
        # Get file info
        file = message.document or message.photo
        if hasattr(file, 'size'):
            file_size = file.size
        else:
            file_size = 0
        
        # Get MIME type
        mime_type = getattr(file, 'mime_type', 'video/mp4') or 'video/mp4'
        
        # Parse range header
        range_header = request.headers.get('Range', '')
        start, end = parse_range_header(range_header, file_size)
        content_length = end - start + 1
        
        print(f"   📊 File: {file_size} bytes, Range: {start}-{end}, MIME: {mime_type}")
        
        # Create response
        if range_header:
            response = web.StreamResponse(
                status=206,
                headers={
                    'Content-Type': mime_type,
                    'Content-Length': str(content_length),
                    'Content-Range': f'bytes {start}-{end}/{file_size}',
                    'Accept-Ranges': 'bytes',
                    'Access-Control-Allow-Origin': '*',
                }
            )
        else:
            response = web.StreamResponse(
                status=200,
                headers={
                    'Content-Type': mime_type,
                    'Content-Length': str(file_size),
                    'Accept-Ranges': 'bytes',
                    'Access-Control-Allow-Origin': '*',
                }
            )
        
        await response.prepare(request)
        
        # Stream the file
        offset = start
        async for chunk in tg_client.iter_download(message.media, offset=start, limit=content_length):
            await response.write(chunk)
            offset += len(chunk)
            if offset > end:
                break
        
        await response.write_eof()
        return response
        
    except Exception as e:
        print(f"   ❌ Error: {e}")
        return web.Response(status=500, text=str(e))


async def get_media_info(request: web.Request) -> web.Response:
    """Get media info for a message."""
    chat_id = int(request.match_info['chat_id'])
    message_id = int(request.match_info['message_id'])
    
    try:
        message = await tg_client.get_messages(chat_id, ids=message_id)
        if not message or not message.media:
            return web.json_response({"error": "Media not found"}, status=404)
        
        file = message.document or message.photo
        
        info = {
            "chat_id": chat_id,
            "message_id": message_id,
            "file_size": getattr(file, 'size', 0),
            "mime_type": getattr(file, 'mime_type', 'video/mp4'),
            "stream_url": f"http://localhost:{CLIENT_PORT}/stream/{chat_id}/{message_id}"
        }
        
        # Get duration if video
        if hasattr(file, 'attributes'):
            for attr in file.attributes:
                if hasattr(attr, 'duration'):
                    info["duration"] = attr.duration
                if hasattr(attr, 'w'):
                    info["width"] = attr.w
                if hasattr(attr, 'h'):
                    info["height"] = attr.h
        
        return web.json_response(info)
        
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def health_check(request: web.Request) -> web.Response:
    """Health check endpoint."""
    return web.json_response({
        "status": "ok",
        "service": "TeleStream Client",
        "port": CLIENT_PORT
    })


async def on_startup(app: web.Application):
    """Initialize Telegram on startup."""
    await initialize_telegram()


async def on_cleanup(app: web.Application):
    """Cleanup on shutdown."""
    if tg_client:
        await tg_client.disconnect()


def main():
    print("\n🎬 TeleStream Client Streamer")
    print("=" * 40)
    
    app = web.Application()
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    
    # Routes
    app.router.add_get('/', health_check)
    app.router.add_get('/stream/{chat_id}/{message_id}', stream_video)
    app.router.add_get('/info/{chat_id}/{message_id}', get_media_info)
    
    print(f"\n🚀 Starting client streamer on port {CLIENT_PORT}")
    print(f"📺 Stream URL format: http://localhost:{CLIENT_PORT}/stream/{{chat_id}}/{{message_id}}")
    print(f"ℹ️  Info URL format: http://localhost:{CLIENT_PORT}/info/{{chat_id}}/{{message_id}}")
    print()
    
    web.run_app(app, host='0.0.0.0', port=CLIENT_PORT, print=None)


if __name__ == "__main__":
    main()
