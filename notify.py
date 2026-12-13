"""Admin alerts and channel logging."""
import time
from config import ADMIN_IDS

_bot = None
_sent = {}


def set_bot(b):
    global _bot
    _bot = b


def get_bot():
    return _bot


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


async def log_event(text):
    """Send activity logs to configured logger channels (manageable in /admin)."""
    if _bot is None:
        return
    from db import get_log_channels
    cids = await get_log_channels()
    if not cids:
        return
    for cid in cids:
        try:
            await _bot.send_message(cid, text, parse_mode="HTML", disable_web_page_preview=True)
        except Exception as e:
            print(f"[log_channel] failed for {cid}: {e}")
