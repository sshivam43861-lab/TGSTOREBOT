import os
from dotenv import load_dotenv

load_dotenv()


def _get_env(*names, default=""):
    for name in names:
        v = os.getenv(name, "").strip().strip("\"\'")
        if v:
            return v
    return default


def _parse_int_list(raw):
    out = []
    for part in str(raw or "").replace(" ", "").split(","):
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            pass
    return out


def _parse_str_list(raw):
    return [p.strip() for p in str(raw or "").split(",") if p.strip()]


BOT_TOKEN = _get_env("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Missing required setting in environment: BOT_TOKEN")

API_ID = _get_env("API_ID")
API_HASH = _get_env("API_HASH")

ADMIN_IDS = _parse_int_list(_get_env("ADMIN_IDS", "ADMIN_ID", default="8841468118"))
if not ADMIN_IDS:
    raise RuntimeError("Missing required setting in environment: ADMIN_ID or ADMIN_IDS")

DATABASE_URL = _get_env("DATABASE_URL", "MONGO_URL", "MONGODB_URI", "MONGO_URI")
SQLITE_PATH = _get_env("SQLITE_PATH", default="/data/bot.db" if os.path.isdir("/data") else "bot_data.db")

DB_NAME = _get_env("DB_NAME", default="TG_X_STOREZBOT")
QC_API_BASE = _get_env("QC_API_BASE", "QC_API_URL").rstrip("/")
LSZ_API_URL = _get_env("LSZ_API_URL", "LZT_API_URL", default="https://prod-api.lzt.market").rstrip("/")
LSZ_API_TOKEN = _get_env("LSZ_API_TOKEN", "LZT_API_TOKEN")
LSZ_INR_RATE = float(_get_env("LSZ_INR_RATE", default="0") or 0)

BOT_TITLE = _get_env("BOT_TITLE", default="TG_X_STOREZBOT")
SUPPORT_LINK = _get_env("SUPPORT_LINK", default="https://t.me/RADHEBHAI_OP")

# Logging channels (RADHEBHAI_OP is force-join, not logger)
LOG_CHANNELS = []
for _cid in (
    _get_env("LOG_CHANNEL_ID", default=""),
    _get_env("LOG_CHANNEL_ID_2", default="-1005814734952"),
):
    LOG_CHANNELS.extend(x for x in _parse_int_list(_cid) if x not in LOG_CHANNELS)

# Must-join verification setup
CHECK_CHANNELS = _parse_int_list(_get_env("CHECK_CHANNELS", default="-1005814376664,-1005814734952"))
JOIN_URLS = _parse_str_list(_get_env("JOIN_URLS", default="https://t.me/RADHEBHAI_OP, https://t.me/RADHEBHAIP1"))

# Payment defaults
CWALLET_ID = _get_env("CWALLET_ID")
UPI_ID = _get_env("UPI_ID", default="sihagchoudhary1@fam")

# Railway healthcheck port (set automatically by Railway Web Services)
_default_port = "8080" if os.getenv("RAILWAY_ENVIRONMENT") else "0"
PORT = int(_get_env("PORT", default=_default_port) or 0)
