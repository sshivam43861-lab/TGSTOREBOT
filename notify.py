"""Admin alerts and channel logging."""
import re
import time
from config import ADMIN_IDS
from flags import flag_for, strip_flags
from utils import B, KB, esc, fmt_curr

_bot = None
_bot_username = ""
_sent = {}


def set_bot(b):
    global _bot
    _bot = b


def set_bot_username(username):
    global _bot_username
    _bot_username = str(username or "").lstrip("@").strip()


def get_bot():
    return _bot


def mask_phone(number):
    s = re.sub(r"[\s\-()]+", "", str(number or "").strip())
    if not s:
        return "N/A"
    if not s.startswith("+") and s.isdigit() and len(s) >= 10:
        s = "+" + s
    if len(s) <= 5:
        keep = max(1, len(s) - 2)
        return s[:keep] + "X" * (len(s) - keep)
    keep = 5 if s.startswith("+") else 4
    return s[:keep] + "X" * (len(s) - keep)


def buy_now_markup():
    if not _bot_username:
        return None
    return KB([B("🛒 Buy Now", url=f"https://t.me/{_bot_username}", style="success")])


def _country_proof_line(country):
    raw = str(country or "Other").strip()
    clean = strip_flags(raw) or raw
    # Strip trailing (year) for flag lookup e.g. "India (2026)" -> "India"
    base = re.sub(r"\s*\([^)]*\)\s*$", "", clean).strip()
    fl = flag_for(base or clean)
    if fl == "\U0001F30D":
        fl = "🏳️"
    return fl, clean


async def alert_admins(text, key=None, every=600):
    now = time.time()
    if key:
        if now - _sent.get(key, 0) < every:
            return
        _sent[key] = now
    if _bot is None:
        print("[alert]", text)
        return
    try:
        from db import get_admins
        admins = await get_admins()
    except Exception:
        admins = ADMIN_IDS
    for a in admins:
        try:
            await _bot.send_message(a, text, parse_mode="HTML")
        except Exception:
            pass


async def log_event(text, reply_markup=None):
    """Send activity logs to configured logger channels (manageable in /admin)."""
    if _bot is None:
        return
    from db import get_log_channels
    cids = await get_log_channels()
    if not cids:
        return
    for cid in cids:
        try:
            await _bot.send_message(
                cid,
                text,
                parse_mode="HTML",
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
        except Exception as e:
            print(f"[log_channel] failed for {cid}: {e}")


async def log_number_purchased(uid, category, country, number, price):
    fl, cname = _country_proof_line(country)
    text = (
        "🛒 <b>NEW NUMBER PURCHASED!</b>\n\n"
        f"👤 <b>Buyer ID:</b> <code>{uid}</code>\n"
        f"📁 <b>Category:</b> <i>{esc(category or 'Fresh Account')}</i>\n"
        f"{fl} <b>Country &amp; Year:</b> <i>{esc(cname)}</i>\n"
        "📞 <b>Phone Number:</b>\n"
        f"<code>{esc(mask_phone(number))}</code>\n"
        f"💵 <b>Price:</b> {fmt_curr(price)}\n\n"
        "📌 <b>Status:</b> <i>Purchase Successful</i>"
    )
    await log_event(text, reply_markup=buy_now_markup())


async def log_otp_received(uid, category, country, number):
    fl, cname = _country_proof_line(country)
    text = (
        "✅ <b>LOGIN OTP RECEIVED!</b>\n\n"
        f"👤 <b>Buyer ID:</b> <code>{uid}</code>\n"
        f"📁 <b>Category:</b> <i>{esc(category or 'Fresh Account')}</i>\n"
        f"{fl} <b>Country &amp; Year:</b> <i>{esc(cname)}</i>\n"
        "📞 <b>Phone Number:</b>\n"
        f"<code>{esc(mask_phone(number))}</code>\n\n"
        "📌 <b>Status:</b> <i>Login Code Delivered</i>"
    )
    await log_event(text, reply_markup=buy_now_markup())
