import asyncio
import copy
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import certifi
from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import DuplicateKeyError

from config import DATABASE_URL, DB_NAME, UPI_ID, QC_API_BASE, LSZ_API_URL, LSZ_API_TOKEN, LSZ_INR_RATE, SQLITE_PATH, LOG_CHANNELS, CHECK_CHANNELS, JOIN_URLS, ADMIN_IDS, API_ID, API_HASH
import notify


# ==================== JSON serialization for SQLite ====================
def _encode_val(v):
    if isinstance(v, ObjectId):
        return {"__oid__": str(v)}
    if isinstance(v, datetime):
        return {"__dt__": v.isoformat()}
    if isinstance(v, dict):
        return {k: _encode_val(val) for k, val in v.items()}
    if isinstance(v, list):
        return [_encode_val(x) for x in v]
    return v


def _decode_val(v):
    if isinstance(v, dict):
        if set(v.keys()) == {"__oid__"}:
            return ObjectId(v["__oid__"])
        if set(v.keys()) == {"__dt__"}:
            return datetime.fromisoformat(v["__dt__"])
        return {k: _decode_val(val) for k, val in v.items()}
    if isinstance(v, list):
        return [_decode_val(x) for x in v]
    return v


def _dumps(doc):
    return json.dumps(_encode_val(doc))


def _loads(raw):
    return _decode_val(json.loads(raw))


def _id_key(val):
    if isinstance(val, ObjectId):
        return f"oid:{val}"
    if isinstance(val, bool):
        return f"bool:{val}"
    if isinstance(val, int):
        return f"int:{val}"
    return f"str:{val}"


def _get_field(doc, path):
    cur = doc
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


def _set_field(doc, path, val):
    parts = str(path).split(".")
    cur = doc
    for part in parts[:-1]:
        if not isinstance(cur.get(part), dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = copy.deepcopy(val)

def _unset_field(doc, path):
    parts = str(path).split(".")
    cur = doc
    for part in parts[:-1]:
        if not isinstance(cur, dict) or part not in cur:
            return
        cur = cur[part]
    if isinstance(cur, dict) and parts[-1] in cur:
        del cur[parts[-1]]


def _matches(doc, flt):
    if not flt:
        return True
    for k, cond in flt.items():
        if k == "$or":
            if not any(_matches(doc, sub) for sub in cond):
                return False
            continue
        if k == "$and":
            if not all(_matches(doc, sub) for sub in cond):
                return False
            continue
        val, exists = _get_field(doc, k)
        if isinstance(cond, dict) and any(op.startswith("$") for op in cond):
            for op, target in cond.items():
                if op == "$in":
                    if not exists or val not in target:
                        return False
                elif op == "$nin":
                    if exists and val in target:
                        return False
                elif op == "$ne":
                    if exists and val == target:
                        return False
                elif op == "$gte":
                    if not exists or val is None or val < target:
                        return False
                elif op == "$gt":
                    if not exists or val is None or val <= target:
                        return False
                elif op == "$lte":
                    if not exists or val is None or val > target:
                        return False
                elif op == "$lt":
                    if not exists or val is None or val >= target:
                        return False
        else:
            if not exists or val != cond:
                return False
    return True


def _eval_expr(doc, expr):
    if isinstance(expr, str) and expr.startswith("$"):
        v, _ = _get_field(doc, expr[1:])
        return v
    if isinstance(expr, dict):
        if "$ifNull" in expr:
            a, fallback = expr["$ifNull"]
            v = _eval_expr(doc, a)
            return _eval_expr(doc, fallback) if v is None else v
        if "$subtract" in expr:
            a, b = expr["$subtract"]
            return (_eval_expr(doc, a) or 0) - (_eval_expr(doc, b) or 0)
        if "$max" in expr:
            return max(_eval_expr(doc, x) for x in expr["$max"])
    return expr


def _apply_update(doc, upd):
    out = copy.deepcopy(doc)
    if isinstance(upd, list):
        for stage in upd:
            if isinstance(stage, dict) and "$set" in stage:
                for k, v in stage["$set"].items():
                    _set_field(out, k, _eval_expr(out, v))
        return out
    if "$set" in upd:
        for k, v in upd["$set"].items():
            _set_field(out, k, v)
    if "$inc" in upd:
        for k, delta in upd["$inc"].items():
            cur, _ = _get_field(out, k)
            _set_field(out, k, (cur or 0) + delta)
    if "$unset" in upd:
        for k in upd["$unset"].keys():
            _unset_field(out, k)
    return out


# ==================== SQLite Mongo-Compatible Backend ====================
class _SqliteCursor:
    def __init__(self, col, flt, proj=None):
        self._col = col
        self._flt = flt or {}
        self._proj = proj
        self._sorts = []
        self._skip = 0
        self._limit = None
        self._iter_rows = None
        self._iter_idx = 0

    def sort(self, key_or_list, direction=1):
        if isinstance(key_or_list, list):
            self._sorts.extend(key_or_list)
        else:
            self._sorts.append((key_or_list, direction))
        return self

    def skip(self, n):
        self._skip = max(0, int(n or 0))
        return self

    def limit(self, n):
        self._limit = max(0, int(n)) if n is not None else None
        return self

    def _run(self):
        rows = self._col._find_all_sync(self._flt)
        for field, direction in reversed(self._sorts):
            rev = direction < 0
            rows.sort(
                key=lambda d: (_get_field(d, field)[0] is not None, _get_field(d, field)[0] or 0)
                if not isinstance(_get_field(d, field)[0], datetime)
                else (True, _get_field(d, field)[0]),
                reverse=rev,
            )
        if self._skip:
            rows = rows[self._skip:]
        if self._limit is not None:
            rows = rows[:self._limit]
        return rows

    async def to_list(self, length=None):
        rows = self._run()
        if length is not None:
            rows = rows[:length]
        return rows

    def __aiter__(self):
        self._iter_rows = self._run()
        self._iter_idx = 0
        return self

    async def __anext__(self):
        if self._iter_idx >= len(self._iter_rows):
            raise StopAsyncIteration
        row = self._iter_rows[self._iter_idx]
        self._iter_idx += 1
        return row


class _SqliteCollection:
    def __init__(self, store, name):
        self._store = store
        self._name = name
        self._unique_fields = set()

    async def create_index(self, keys, unique=False):
        if unique and isinstance(keys, str):
            self._unique_fields.add(keys)

    def _find_all_sync(self, flt):
        with self._store.lock:
            cur = self._store.conn.execute("SELECT data FROM docs WHERE col = ?", (self._name,))
            out = []
            for (raw,) in cur.fetchall():
                doc = _loads(raw)
                if _matches(doc, flt):
                    out.append(doc)
            return out

    async def find_one(self, flt=None, projection=None):
        with self._store.lock:
            cur = self._store.conn.execute("SELECT data FROM docs WHERE col = ?", (self._name,))
            for (raw,) in cur.fetchall():
                doc = _loads(raw)
                if _matches(doc, flt):
                    return doc
            return None

    def find(self, flt=None, projection=None):
        return _SqliteCursor(self, flt, projection)

    async def count_documents(self, flt=None):
        return len(self._find_all_sync(flt or {}))

    async def insert_one(self, doc):
        d = copy.deepcopy(doc)
        if "_id" not in d or d["_id"] is None:
            d["_id"] = ObjectId()
        key = _id_key(d["_id"])
        with self._store.lock:
            if self._unique_fields:
                existing = self._find_all_sync({})
                for uf in self._unique_fields:
                    uv, ok = _get_field(d, uf)
                    if ok and any(_get_field(ex, uf) == (uv, True) for ex in existing):
                        raise DuplicateKeyError(f"Duplicate key on {uf}")
            try:
                self._store.conn.execute(
                    "INSERT INTO docs (col, id, data) VALUES (?, ?, ?)",
                    (self._name, key, _dumps(d)),
                )
                self._store.conn.commit()
            except sqlite3.IntegrityError as e:
                raise DuplicateKeyError(str(e)) from e
        return SimpleNamespace(inserted_id=d["_id"])

    async def update_one(self, flt, upd, upsert=False):
        with self._store.lock:
            cur = self._store.conn.execute("SELECT id, data FROM docs WHERE col = ?", (self._name,))
            for row_id, raw in cur.fetchall():
                doc = _loads(raw)
                if _matches(doc, flt):
                    new_doc = _apply_update(doc, upd)
                    self._store.conn.execute(
                        "UPDATE docs SET data = ? WHERE col = ? AND id = ?",
                        (_dumps(new_doc), self._name, row_id),
                    )
                    self._store.conn.commit()
                    mod = 1 if new_doc != doc else 0
                    return SimpleNamespace(matched_count=1, modified_count=mod)
            if upsert:
                base = {k: v for k, v in (flt or {}).items() if not str(k).startswith("$") and not isinstance(v, dict)}
                new_doc = _apply_update(base, upd)
                if "_id" not in new_doc or new_doc["_id"] is None:
                    new_doc["_id"] = ObjectId()
                self._store.conn.execute(
                    "INSERT INTO docs (col, id, data) VALUES (?, ?, ?)",
                    (self._name, _id_key(new_doc["_id"]), _dumps(new_doc)),
                )
                self._store.conn.commit()
                return SimpleNamespace(matched_count=0, modified_count=1)
            return SimpleNamespace(matched_count=0, modified_count=0)

    async def find_one_and_update(self, flt, upd):
        with self._store.lock:
            cur = self._store.conn.execute("SELECT id, data FROM docs WHERE col = ?", (self._name,))
            for row_id, raw in cur.fetchall():
                doc = _loads(raw)
                if _matches(doc, flt):
                    new_doc = _apply_update(doc, upd)
                    self._store.conn.execute(
                        "UPDATE docs SET data = ? WHERE col = ? AND id = ?",
                        (_dumps(new_doc), self._name, row_id),
                    )
                    self._store.conn.commit()
                    return doc
            return None

    async def delete_many(self, flt):
        with self._store.lock:
            cur = self._store.conn.execute("SELECT id, data FROM docs WHERE col = ?", (self._name,))
            del_ids = [row_id for row_id, raw in cur.fetchall() if _matches(_loads(raw), flt)]
            if del_ids:
                placeholders = ",".join("?" for _ in del_ids)
                self._store.conn.execute(
                    f"DELETE FROM docs WHERE col = ? AND id IN ({placeholders})",
                    (self._name, *del_ids),
                )
                self._store.conn.commit()
            return SimpleNamespace(deleted_count=len(del_ids))


class _SqliteStore:
    def __init__(self, path):
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS docs (col TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (col, id))"
        )
        self.conn.commit()
        self._cols = {}

    def __getitem__(self, name):
        if name not in self._cols:
            self._cols[name] = _SqliteCollection(self, name)
        return self._cols[name]


# ==================== Backend Selection & Proxy ====================
_client = None
_mongo_db = None
_sqlite_store = None


def _activate_sqlite(reason=""):
    global _mongo_db, _sqlite_store
    _mongo_db = None
    if _sqlite_store is None:
        _sqlite_store = _SqliteStore(SQLITE_PATH)
    if reason:
        print(f"[db] {reason} -> using built-in SQLite ({SQLITE_PATH})")
    else:
        print(f"[db] Using built-in SQLite ({SQLITE_PATH})")


if DATABASE_URL:
    try:
        _client_kwargs = {"serverSelectionTimeoutMS": 5000, "connectTimeoutMS": 5000}
        if (
            DATABASE_URL.startswith("mongodb+srv://")
            or "tls=true" in DATABASE_URL.lower()
            or "ssl=true" in DATABASE_URL.lower()
        ):
            _client_kwargs["tlsCAFile"] = certifi.where()
        _client = AsyncIOMotorClient(DATABASE_URL, **_client_kwargs)
        _mongo_db = _client[DB_NAME]
    except Exception as e:
        _activate_sqlite(f"MongoDB config error ({e})")
else:
    _activate_sqlite("No DATABASE_URL/MONGO_URL set")


class _CollectionProxy:
    def __init__(self, name):
        self._name = name

    def _target(self):
        if _mongo_db is not None:
            return _mongo_db[self._name]
        if _sqlite_store is None:
            _activate_sqlite()
        return _sqlite_store[self._name]

    def __getattr__(self, item):
        return getattr(self._target(), item)


db = None  # kept for backwards compatibility if imported
users = _CollectionProxy("users")
orders = _CollectionProxy("orders")            # history of everything a user bought
txns = _CollectionProxy("transactions")        # recharge requests
used_utrs = _CollectionProxy("used_utrs")      # UTR / txn ids that can never be used again
tasks = _CollectionProxy("s3_tasks")           # running OTP orders (Server 3 + WhatsApp)
smm_orders = _CollectionProxy("smm_orders")
settings_col = _CollectionProxy("settings")
tg_stock = _CollectionProxy("tg_stock")

def _default_force_channels():
    out = []
    for idx, url in enumerate(JOIN_URLS):
        cid = CHECK_CHANNELS[idx] if idx < len(CHECK_CHANNELS) else None
        if cid is None and "t.me/" in url and "+" not in url:
            cid = "@" + url.split("t.me/", 1)[1].strip("/").split("?")[0]
        title = url.split("t.me/", 1)[1].strip("/") if "t.me/" in url else f"Channel {idx + 1}"
        if cid is not None:
            out.append({"chat_id": cid, "url": url, "title": title})
    for idx in range(len(JOIN_URLS), len(CHECK_CHANNELS)):
        out.append({"chat_id": CHECK_CHANNELS[idx], "url": "", "title": str(CHECK_CHANNELS[idx])})
    return out


DEFAULTS = {
    "services": {"tg": True, "wa": True, "otp": True, "smm": True},
    "api_keys": {"s2": "", "s3": "", "smm": ""},
    "profit": {"s2": 0.0, "s3": 0.0, "smm": 0.0},
    "country_prices": {},
    "lsz_extra_inr": 30.0,
    "QC_API_BASE": QC_API_BASE,
    "auto_upi_active": True,
    "manual_upi_active": True,
    "AUTO_UPI_ID": UPI_ID,
    "UTR_API_URL": "https://subdict.qzz.io/check",
    "UTR_API_MAIL": "",
    "UTR_API_PASS": "",
    "MANUAL_UPI_ID": UPI_ID,
    "MANUAL_QR_FILE_ID": None,
    "log_channels": list(LOG_CHANNELS),
    "force_channels": _default_force_channels(),
    "admins": list(ADMIN_IDS),
    "panels": [],
    "tg_api_id": API_ID,
    "tg_api_hash": API_HASH,
    "lsz_api_url": LSZ_API_URL,
    "lsz_api_token": LSZ_API_TOKEN or "eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzUxMiJ9.eyJzdWIiOjEwNzI3MzA5LCJpc3MiOiJsenQiLCJpYXQiOjE3OTczNTA2MTQsImp0aSI6IjEwNTY3MDciLCJzY29wZSI6ImJhc2ljIHJlYWQgcG9zdCBjb252ZXJzYXRlIHBheW1lbnQgaW52b2ljZSBjaGF0Ym94IG1hcmtldCIsImV4cCI6MTk1NTAzMDYxNH0.tns74-EQUS1sZrOdqEAauEwT8WhRLqLevjs6ZWCMpkQWs6zGf1gXP7O-2LHNlYzivUJJs5FVvOKpzmR9rimHeG0pwbhchAQnE2HUFu2GUDgh0zOlshPumqmlm3-O9zw9UQJEdl8GCCR4gaTkTtebNfF4D3bVKcb0bgCAmdRSJ2Q",
    "lsz_inr_rate": LSZ_INR_RATE,
}

_cache = {"t": 0.0, "v": None}


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def init_indexes():
    if _mongo_db is not None and _client is not None:
        for attempt in range(1, 4):
            try:
                await _client.admin.command("ping")
                await tasks.create_index("order_id", unique=True)
                await tasks.create_index("status")
                await smm_orders.create_index([("user_id", 1), ("order_id", 1)])
                await orders.create_index([("user_id", 1), ("date", -1)])
                await txns.create_index("status")
                print("[db] Connected to MongoDB successfully.")
                return
            except Exception as e:
                print(f"[db] MongoDB connection attempt {attempt}/3 failed: {e}")
                if attempt < 3:
                    await asyncio.sleep(2)
        _activate_sqlite("MongoDB unreachable")
    await tasks.create_index("order_id", unique=True)
    await tasks.create_index("status")
    await smm_orders.create_index([("user_id", 1), ("order_id", 1)])
    await orders.create_index([("user_id", 1), ("date", -1)])
    await txns.create_index("status")


async def get_settings(force=False):
    if not force and _cache["v"] is not None and time.time() - _cache["t"] < 3:
        return _cache["v"]
    doc = await settings_col.find_one({"_id": "bot_settings"})
    if not doc:
        doc = {"_id": "bot_settings", **copy.deepcopy(DEFAULTS)}
        await settings_col.insert_one(dict(doc))
    else:
        patch = {}
        for k, v in DEFAULTS.items():
            if k not in doc:
                patch[k] = copy.deepcopy(v)
            elif isinstance(v, dict):
                for kk, vv in v.items():
                    if kk not in doc[k]:
                        patch[f"{k}.{kk}"] = vv
        if UPI_ID:
            if not doc.get("AUTO_UPI_ID"):
                patch["AUTO_UPI_ID"] = UPI_ID
            if not doc.get("MANUAL_UPI_ID"):
                patch["MANUAL_UPI_ID"] = UPI_ID
        if QC_API_BASE and not doc.get("QC_API_BASE"):
            patch["QC_API_BASE"] = QC_API_BASE
        if patch:
            await settings_col.update_one({"_id": "bot_settings"}, {"$set": patch})
            doc = await settings_col.find_one({"_id": "bot_settings"})
    _cache.update(t=time.time(), v=doc)
    return doc


async def set_setting(**kv):
    """set_setting(**{"api_keys.s2": "qc_s2_..."})"""
    await settings_col.update_one({"_id": "bot_settings"}, {"$set": kv}, upsert=True)
    _cache["v"] = None


async def service_on(key):
    return bool((await get_settings())["services"].get(key, True))


async def profit_pct(server):
    return float((await get_settings())["profit"].get(server, 0.0) or 0.0)


async def get_log_channels():
    return list((await get_settings()).get("log_channels") or [])


async def get_force_channels():
    return list((await get_settings()).get("force_channels") or [])


async def get_admins():
    extra = (await get_settings()).get("admins") or []
    out = list(ADMIN_IDS)
    for x in extra:
        try:
            xi = int(x)
            if xi not in out:
                out.append(xi)
        except Exception:
            pass
    return out


async def is_admin(uid):
    if uid in ADMIN_IDS:
        return True
    return int(uid) in await get_admins()


async def get_panels():
    return list((await get_settings()).get("panels") or [])


async def get_lsz_config():
    s = await get_settings()
    url = str(s.get('lsz_api_url') or LSZ_API_URL or 'https://prod-api.lzt.market').strip().rstrip('/')
    tok = str(LSZ_API_TOKEN or s.get('lsz_api_token') or '').strip()
    rate = float(s.get('lsz_inr_rate') or LSZ_INR_RATE or 0.0)
    return url, tok, rate

async def get_tg_api():
    s = await get_settings()
    aid = str(API_ID or s.get("tg_api_id") or "").strip()
    ahash = str(API_HASH or s.get("tg_api_hash") or "").strip()
    return aid, ahash


# ---------- wallet (atomic) ----------
async def get_balance(uid):
    u = await users.find_one({"_id": uid}, {"balance": 1}) or {}
    return round(float(u.get("balance", 0.0) or 0.0), 2)


async def charge(uid, amount):
    amount = round(float(amount), 2)
    r = await users.update_one({"_id": uid, "balance": {"$gte": amount}}, {"$inc": {"balance": -amount}})
    return r.modified_count == 1


async def refund(uid, amount):
    amount = round(float(amount), 2)
    try:
        await users.update_one({"_id": uid}, {"$inc": {"balance": amount}})
        return True
    except Exception:
        print(f"[wallet] !!! REFUND FAILED user={uid} amount={amount}")
        await notify.alert_admins(f"🚨 <b>REFUND FAILED</b> user <code>{uid}</code> amount ₹{amount:g} - credit manually with /credit")
        return False

async def get_country_price(cc):
    s = await get_settings()
    prices = s.get("country_prices") or {}
    cc_up = str(cc).upper().strip()
    val = prices.get(cc_up)
    return float(val) if val is not None and float(val) > 0 else None


async def get_all_country_prices():
    s = await get_settings()
    prices = s.get("country_prices") or {}
    return {str(k).upper(): float(v) for k, v in prices.items() if v is not None and float(v) > 0}


async def set_country_price(cc, price):
    cc_up = str(cc).upper().strip()
    if price is None or float(price) <= 0:
        await settings_col.update_one({"_id": "bot_settings"}, {"$unset": {f"country_prices.{cc_up}": ""}})
    else:
        await settings_col.update_one({"_id": "bot_settings"}, {"$set": {f"country_prices.{cc_up}": round(float(price), 2)}})
    _cache["v"] = None


async def reset_all_country_prices():
    await settings_col.update_one({"_id": "bot_settings"}, {"$set": {"country_prices": {}}})
    _cache["v"] = None

async def get_lsz_extra_inr():
    s = await get_settings()
    val = s.get("lsz_extra_inr")
    return float(val) if val is not None else 30.0

