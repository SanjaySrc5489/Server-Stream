"""
TeleStream Login Script
Run this once to login and generate session.encrypted

Usage: python login.py
"""

import asyncio
from pathlib import Path
from getpass import getpass

# Get API credentials directly (no .env needed for login)
print("\n🔐 TeleStream Login Script")
print("=" * 40)
print("\nGet your API credentials from: https://my.telegram.org\n")

try:
    API_ID = int(input("Enter API_ID (number): "))
    API_HASH = input("Enter API_HASH: ").strip()
    PHONE = input("Enter Phone Number (with country code, e.g. +91...): ").strip()
except ValueError:
    print("❌ API_ID must be a number!")
    exit(1)

# Now import telethon
from telethon import TelegramClient
from telethon.sessions import StringSession
from cryptography.fernet import Fernet
import hashlib
import base64


def get_encryption_key(api_id: int, api_hash: str) -> bytes:
    """Generate encryption key from credentials."""
    combined = f"{api_id}:{api_hash}"
    return base64.urlsafe_b64encode(hashlib.sha256(combined.encode()).digest())


def encrypt_session(session_string: str, key: bytes) -> bytes:
    """Encrypt session for storage."""
    fernet = Fernet(key)
    return fernet.encrypt(session_string.encode())


async def main():
    print("\n⏳ Connecting to Telegram...")
    
    client = TelegramClient(StringSession(), API_ID, API_HASH)
    await client.connect()
    
    # Send code request
    print(f"📱 Sending OTP to {PHONE}...")
    result = await client.send_code_request(PHONE)
    
    # Get OTP from user
    code = input("\n✉️  Enter the OTP code you received: ").strip()
    
    try:
        await client.sign_in(PHONE, code, phone_code_hash=result.phone_code_hash)
    except Exception as e:
        if "Two-steps verification" in str(e) or "password" in str(e).lower():
            print("\n🔒 Two-Factor Authentication is enabled!")
            password = getpass("Enter your 2FA password: ")
            await client.sign_in(password=password)
        else:
            raise
    
    # Get session string
    session_string = client.session.save()
    
    # Save encrypted session
    key = get_encryption_key(API_ID, API_HASH)
    encrypted = encrypt_session(session_string, key)
    Path("session.encrypted").write_bytes(encrypted)
    
    # Get user info
    me = await client.get_me()
    
    print("\n" + "=" * 40)
    print("✅ LOGIN SUCCESSFUL!")
    print("=" * 40)
    print(f"👤 User: {me.first_name} (@{me.username})")
    print(f"🆔 User ID: {me.id}")
    print(f"📁 Session saved to: session.encrypted")
    
    # Also update/create .env file
    env_content = f"""# Telegram API Credentials
API_ID={API_ID}
API_HASH={API_HASH}

# Server Configuration (auto-generated)
API_SECRET_KEY=telestream_secret_key_change_me
WEBHOOK_SECRET=webhook_secret_change_me

# Client Webhook URL
WEBHOOK_URL=http://localhost:8080/webhook

# Rate limiting
RATE_LIMIT_PER_MINUTE=60
"""
    Path(".env").write_text(env_content)
    print(f"📝 .env file updated with your credentials")
    
    print("\n🚀 You can now start the server with:")
    print("   uvicorn main:app --reload --host 0.0.0.0 --port 8000")
    
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
