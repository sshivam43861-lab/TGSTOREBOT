"""Admin alerts and channel logging."""
import time
from config import ADMIN_IDS, LOG_CHANNELS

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
    for a in ADMIN_IDS:
        try:
            await _bot.send_message(a, text, parse_mode="HTML")
        except Exception:
            pass


async def log_event(text):
    """Send activity logs to configured LOG_CHANNEL_ID / LOG_CHANNEL_ID_2."""
    if _bot is None or not LOG_CHANNELS:
        return
    for cid in LOG_CHANNELS:
        try:
            await _bot.send_message(cid, text, parse_mode="HTML", disable_web_page_preview=True)
        except Exception as e:
            print(f"[log_channel] failed for {cid}: {e}")
