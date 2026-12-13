"""Real Telegram account login (admin stock) and live OTP retrieval via Telethon StringSession."""
import re
import time
from datetime import timedelta
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import (
    SessionPasswordNeededError,
    PhoneCodeInvalidError,
    PhoneCodeExpiredError,
    PasswordHashInvalidError,
    PhoneNumberInvalidError,
    FloodWaitError,
    ApiIdInvalidError,
)

# admin_id -> {"client": TelegramClient, "phone": str, "hash": str, "ts": float}
_pending = {}

_CODE_PATTERNS = [
    re.compile(r"(?:Login code|login code|Verification code|verification code|Code|code)[:\s]+(\d{4,8})"),
    re.compile(r"\b(\d{5,6})\b"),
]


def normalize_phone(phone):
    p = re.sub(r"[^\d+]", "", str(phone or "").strip())
    if p and not p.startswith("+"):
        p = "+" + p
    return p


def extract_otp_code(text):
    text = str(text or "")
    for rx in _CODE_PATTERNS:
        m = rx.search(text)
        if m:
            return m.group(1)
    return None


async def cancel_login(admin_id):
    entry = _pending.pop(admin_id, None)
    if entry:
        try:
            await entry["client"].disconnect()
        except Exception:
            pass


async def start_login(admin_id, phone, api_id, api_hash):
    await cancel_login(admin_id)
    phone = normalize_phone(phone)
    if len(phone) < 8:
        return False, "❌ Invalid phone number. Include country code (e.g. +919876543210)."
    try:
        aid = int(str(api_id).strip())
    except Exception:
        return False, "❌ Invalid API_ID. Set a valid Telegram API_ID & API_HASH first."
    if not api_hash:
        return False, "❌ Missing API_HASH. Set Telegram API_ID & API_HASH first."

    client = TelegramClient(StringSession(), aid, str(api_hash).strip())
    try:
        await client.connect()
        sent = await client.send_code_request(phone)
        _pending[admin_id] = {
            "client": client,
            "phone": phone,
            "hash": sent.phone_code_hash,
            "ts": time.time(),
        }
        return True, f"📩 OTP sent to <code>{phone}</code>."
    except PhoneNumberInvalidError:
        await client.disconnect()
        return False, "❌ Invalid phone number format. Use +CountryCodeNumber."
    except ApiIdInvalidError:
        await client.disconnect()
        return False, "❌ Invalid API_ID / API_HASH. Check your Telegram API credentials."
    except FloodWaitError as e:
        await client.disconnect()
        return False, f"⏳ Telegram rate limit. Wait {e.seconds} seconds and try again."
    except Exception as e:
        await client.disconnect()
        return False, f"❌ Could not send OTP: {e}"


async def verify_otp(admin_id, otp_input):
    entry = _pending.get(admin_id)
    if not entry:
        return "expired", None, "⌛ Login session expired. Start again."
    code = re.sub(r"\D", "", str(otp_input or ""))
    if len(code) < 4:
        return "bad_code", None, "❌ Send only the numeric OTP code (e.g. 12345)."
    client = entry["client"]
    try:
        await client.sign_in(phone=entry["phone"], code=code, phone_code_hash=entry["hash"])
        session_str = client.session.save()
        await cancel_login(admin_id)
        return "ok", session_str, "✅ Logged in successfully (no 2FA)."
    except SessionPasswordNeededError:
        return "2fa_needed", None, "🔐 2-Step Verification is enabled on this account."
    except PhoneCodeInvalidError:
        return "bad_code", None, "❌ Wrong OTP code. Check and send again."
    except PhoneCodeExpiredError:
        await cancel_login(admin_id)
        return "expired", None, "⌛ OTP expired. Start login again."
    except FloodWaitError as e:
        await cancel_login(admin_id)
        return "error", None, f"⏳ Telegram FloodWait: try after {e.seconds}s."
    except Exception as e:
        await cancel_login(admin_id)
        return "error", None, f"❌ Login failed: {e}"


async def verify_2fa(admin_id, password):
    entry = _pending.get(admin_id)
    if not entry:
        return "expired", None, "⌛ Login session expired. Start again."
    pw = str(password or "")
    if not pw:
        return "bad_2fa", None, "❌ Send the 2FA password."
    client = entry["client"]
    try:
        await client.sign_in(password=pw)
        session_str = client.session.save()
        await cancel_login(admin_id)
        return "ok", session_str, "✅ Logged in with 2FA password!"
    except PasswordHashInvalidError:
        return "bad_2fa", None, "❌ Wrong 2FA password. Try sending it again."
    except Exception as e:
        await cancel_login(admin_id)
        return "error", None, f"❌ 2FA login failed: {e}"


async def fetch_latest_otp(session_str, api_id, api_hash, after_dt=None):
    if not session_str:
        return "dead", None, "No active session saved for this order."
    try:
        aid = int(str(api_id).strip())
    except Exception:
        return "error", None, "Telegram API_ID is not configured."
    if not api_hash:
        return "error", None, "Telegram API_HASH is not configured."

    client = TelegramClient(StringSession(session_str), aid, str(api_hash).strip())
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return "dead", None, "❌ This account session is no longer logged in."
        msgs = await client.get_messages(777000, limit=8)
        cutoff = (after_dt - timedelta(seconds=15)) if after_dt else None
        for m in msgs or []:
            txt = getattr(m, "message", None) or getattr(m, "raw_text", None) or ""
            if not txt:
                continue
            mdate = getattr(m, "date", None)
            if cutoff and mdate:
                mdate_naive = mdate.replace(tzinfo=None) if mdate.tzinfo else mdate
                if mdate_naive < cutoff:
                    continue
            code = extract_otp_code(txt)
            if code:
                return "ok", code, txt
        return "wait", None, "⏳ No new OTP received after purchase yet."
    except Exception as e:
        return "error", None, f"⚠️ Error reading OTP: {e}"
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass
