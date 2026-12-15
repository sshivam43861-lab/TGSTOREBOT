"""LSZ / LZT Market API client for Server 2 Telegram accounts."""
import asyncio
import ssl
import time
import aiohttp
import certifi
from db import get_lsz_config, profit_pct
from flags import flag_for, country_name_for
from flows import with_profit
import notify

_session = None
_fx_cache = {"t": 0.0, "usd_inr": 87.0, "rub_inr": 0.92, "eur_inr": 92.0}
_items_cache = {"t": 0.0, "rows": None}


async def _sess():
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=35),
            connector=aiohttp.TCPConnector(
                ssl=ssl.create_default_context(cafile=certifi.where()),
                limit=20,
                ttl_dns_cache=300,
            ),
        )
    return _session


async def close_session():
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
        _session = None


async def is_configured():
    _url, token, _rate = await get_lsz_config()
    return bool(token)


async def _fx_rates():
    now = time.time()
    if now - _fx_cache["t"] < 21600:
        return _fx_cache
    try:
        s = await _sess()
        async with s.get("https://open.er-api.com/v6/latest/USD", timeout=aiohttp.ClientTimeout(total=10)) as r:
            d = await r.json(content_type=None)
            rates = (d or {}).get("rates") or {}
            usd_inr = float(rates.get("INR") or 0)
            usd_rub = float(rates.get("RUB") or 0)
            usd_eur = float(rates.get("EUR") or 0)
            if usd_inr > 10:
                _fx_cache["usd_inr"] = usd_inr
                if usd_rub > 1:
                    _fx_cache["rub_inr"] = usd_inr / usd_rub
                if usd_eur > 0.1:
                    _fx_cache["eur_inr"] = usd_inr / usd_eur
                _fx_cache["t"] = now
    except Exception:
        pass
    return _fx_cache


async def to_inr(amount, currency="rub", custom_rate=0.0):
    amt = float(amount or 0)
    if custom_rate and float(custom_rate) > 0:
        return round(amt * float(custom_rate), 2)
    cur = str(currency or "rub").lower()
    if cur == "inr":
        return round(amt, 2)
    fx = await _fx_rates()
    if cur == "usd":
        return round(amt * fx["usd_inr"], 2)
    if cur == "eur":
        return round(amt * fx["eur_inr"], 2)
    return round(amt * fx["rub_inr"], 2)


async def request(method, path, params=None, json=None, timeout=35, token=None, base_url=None):
    cfg_url, cfg_tok, _ = await get_lsz_config()
    url = (base_url or cfg_url or "https://prod-api.lzt.market").rstrip("/")
    tok = (token if token is not None else cfg_tok).strip()
    if not tok:
        return 0, {"errors": ["Server 2 is not configured"]}
    headers = {
        "Authorization": f"Bearer {tok}",
        "Accept": "application/json",
    }
    try:
        s = await _sess()
        async with s.request(
            method,
            url + path,
            params=params,
            json=json,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as r:
            try:
                data = await r.json(content_type=None)
            except Exception:
                data = {"errors": [f"HTTP {r.status} invalid response"]}
            if not isinstance(data, dict):
                data = {"data": data}
            return r.status, data
    except asyncio.TimeoutError:
        return 0, {"errors": ["Server 2 timed out. Please try again."]}
    except Exception as e:
        return 0, {"errors": ["Server 2 is temporarily busy. Please try again."]}


def _err_msg(data, default="Server 2 request failed"):
    if not isinstance(data, dict):
        return default
    errs = data.get("errors")
    if isinstance(errs, list) and errs:
        return "; ".join(str(x) for x in errs[:3])
    if isinstance(errs, dict) and errs:
        return "; ".join(f"{k}: {v}" for k, v in list(errs.items())[:3])
    return str(data.get("error") or data.get("message") or default)


async def get_balance(token=None, base_url=None):
    st, d = await request("GET", "/me", token=token, base_url=base_url, timeout=20)
    if st in (401, 403):
        return False, 0.0, "", _err_msg(d, "Invalid LSZ Market token")
    if st == 0 or d.get("errors"):
        return False, 0.0, "", _err_msg(d)
    u = d.get("user") if isinstance(d.get("user"), dict) else d
    bal = float(u.get("balance") or 0)
    cur = str(u.get("currency") or d.get("currency") or "rub").upper()
    return True, bal, cur, ""


def _extract_country_code(item):
    raw = str(item.get("telegram_country") or item.get("country") or "").strip()
    if not raw:
        return "XX"
    if len(raw) == 2 and raw.isalpha():
        return raw.upper()
    return raw[:12].upper()


def _normalize_item(item, pct, custom_rate, fx, top_cur="rub"):
    iid = item.get("item_id")
    if not iid:
        return None
    lzt_price = float(item.get("price") or 0)
    cur = str(item.get("price_currency") or top_cur or "rub").lower()
    if custom_rate and float(custom_rate) > 0:
        inr_cost = lzt_price * float(custom_rate)
    elif cur == "inr":
        inr_cost = lzt_price
    elif cur == "usd":
        inr_cost = lzt_price * fx["usd_inr"]
    elif cur == "eur":
        inr_cost = lzt_price * fx["eur_inr"]
    else:
        inr_cost = lzt_price * fx["rub_inr"]
    sell_inr = with_profit(inr_cost, pct, whole=True)
    cc = _extract_country_code(item)
    cname = country_name_for(cc)
    flag = flag_for(cc if len(cc) == 2 else cname)

    title_lower = str(item.get("title_en") or item.get("title") or "").lower()
    is_prem = bool(item.get("telegram_premium")) or "premium" in title_lower
    has_star = "star" in title_lower or "⭐" in str(item.get("title") or "")
    is_spam = bool(item.get("telegram_spam_block")) or "spam" in title_lower or "spamblock" in title_lower
    is_old = "old" in title_lower or "year" in title_lower or "20" in title_lower or "aged" in title_lower
    is_reseller = "reseller" in title_lower or "shop" in title_lower or "store" in title_lower
    is_autolog = "autolog" in title_lower or "logger" in title_lower or "auto" in title_lower or "autoreg" in title_lower

    origin = str(item.get("item_origin") or "Autoreg").strip()
    resale_origin = str(item.get("resale_item_origin") or "").strip()
    last_seen_ts = int(item.get("telegram_last_seen") or 0)
    uploaded_ts = int(item.get("published_date") or 0)
    
    # spam: telegram_spam_block == 1 or -1 or true -> "Yes" / "No"
    sp = item.get("telegram_spam_block")
    is_spam_bool = (sp == 1 or sp == True or (isinstance(sp, int) and sp > 0) or "spam" in title_lower)
    
    # 2fa: telegram_password
    pw_val = item.get("telegram_password")
    has_2fa_bool = bool(pw_val and pw_val != 0 and pw_val != "0")
    
    # email: telegram_email
    has_email = bool(item.get("telegram_email"))
    
    # channels / groups / admin
    ch_count = int(item.get("telegram_channels_count") or 0)
    grp_count = int(item.get("telegram_chats_count") or int(item.get("telegram_conversations_count") or 0))
    adm_count = int(item.get("telegram_admin_count") or 0)

    return {
        "item_id": int(iid),
        "title": str(item.get("title_en") or item.get("title") or "Telegram Account").strip(),
        "country_code": cc,
        "country_name": cname,
        "flag": flag,
        "lzt_price": lzt_price,
        "currency": cur,
        "inr_cost": round(inr_cost, 2),
        "my_price": sell_inr,
        "has_2fa": has_2fa_bool,
        "spam_block": is_spam_bool,
        "premium": is_prem,
        "star": has_star,
        "old": is_old,
        "origin": origin,
        "resale_origin": resale_origin,
        "uploaded_ts": uploaded_ts,
        "last_seen_ts": last_seen_ts,
        "channels": ch_count,
        "groups": grp_count,
        "admin": adm_count,
        "email": has_email,
    }


async def list_items(force=False):
    now = time.time()
    if False:
        return _items_cache["rows"], None
    _, _, custom_rate = await get_lsz_config()
    pct = await profit_pct("s2")
    fx = await _fx_rates()
    raw_items = []
    top_cur = "rub"
    for page in (1, 2):
        st, d = await request("GET", "/telegram", params={"order_by": "price_to_up", "page": page}, timeout=30)
        if st in (401, 403):
            msg = _err_msg(d, "Invalid LSZ Market token")
            await notify.alert_admins(f"🚨 <b>LSZ Market auth error:</b> <code>{msg}</code>", key="lsz:auth")
            return None, msg
        if st == 0 or d.get("errors"):
            if _items_cache["rows"] is not None and page == 1:
                return _items_cache["rows"], None
            return None, _err_msg(d)
        top_cur = str(d.get("currency") or top_cur).lower()
        batch = d.get("items") or []
        raw_items.extend(batch)
        if not d.get("hasNextPage") or len(batch) < 20:
            break
    out = []
    seen = set()
    for it in raw_items:
        norm = _normalize_item(it, pct, custom_rate, fx, top_cur=top_cur)
        if norm and norm["item_id"] not in seen and norm["my_price"] > 0:
            seen.add(norm["item_id"])
            out.append(norm)
    out.sort(key=lambda x: x["my_price"])
    _items_cache.update(t=now, rows=out)
    return out, None


async def list_countries(force=False):
    items, err = await list_items(force=force)
    if items is None:
        return None, err
    grouped = {}
    for it in items:
        cc = it["country_code"]
        g = grouped.get(cc)
        if g is None:
            grouped[cc] = {
                "country_code": cc,
                "name": f"{it['flag']} {it['country_name']}",
                "country_name": it["country_name"],
                "my_price": it["my_price"],
                "stock": 1,
            }
        else:
            g["stock"] += 1
            if it["my_price"] < g["my_price"]:
                g["my_price"] = it["my_price"]
    rows = sorted(grouped.values(), key=lambda r: (r["my_price"], -r["stock"]))
    return rows, None


async def items_for_country(cc, force=False):
    items, err = await list_items(force=force)
    if items is None:
        return None, err
    return [it for it in items if it["country_code"] == str(cc).upper()], None


def _extract_login_fields(item):
    ld = item.get("loginData") if isinstance(item.get("loginData"), dict) else {}
    phone = (
        item.get("telegram_phone")
        or ld.get("phone")
        or ld.get("login")
        or item.get("phone")
        or ""
    )
    pw = (
        ld.get("password")
        or item.get("telegram_password_text")
        or item.get("password")
        or ""
    )
    raw = str(ld.get("raw") or "")
    phone = str(phone).strip()
    if phone and not phone.startswith("+") and phone.isdigit():
        phone = "+" + phone
    return phone, str(pw or "").strip(), raw


async def buy_item(item_id, expected_lzt_price):
    st, d = await request(
        "POST",
        f"/{int(item_id)}/fast-buy",
        json={"price": float(expected_lzt_price)},
        timeout=60,
    )
    if st in (401, 403):
        msg = _err_msg(d, "Server 2 auth error")
        await notify.alert_admins(f"🚨 <b>LSZ Market token error:</b> <code>{msg}</code>", key="lsz:auth")
        return False, None, msg
    if st >= 400 or d.get("errors"):
        msg = _err_msg(d, "Purchase failed on Server 2")
        if "balance" in msg.lower() or "money" in msg.lower() or "недостаточно" in msg.lower():
            await notify.alert_admins(f"🚨 <b>LSZ Market wallet low!</b> {msg}", key="lsz:funds")
            return False, None, "⚠️ Service temporarily unavailable. Please try later."
        return False, None, msg
    _items_cache["rows"] = None
    item = d.get("item") if isinstance(d.get("item"), dict) else {}
    phone, pw, raw = _extract_login_fields(item)
    if not phone:
        _, det = await request("GET", f"/{int(item_id)}", timeout=25)
        it2 = det.get("item") if isinstance(det.get("item"), dict) else {}
        if it2:
            p2, pw2, raw2 = _extract_login_fields(it2)
            phone = phone or p2
            pw = pw or pw2
            raw = raw or raw2
            if not item:
                item = it2
    return True, {
        "item_id": int(item_id),
        "phone": phone or f"ID-{item_id}",
        "password": pw,
        "raw": raw,
        "country": country_name_for(_extract_country_code(item)) if item else "Telegram",
    }, ""


async def get_login_code(item_id):
    st, d = await request("GET", f"/{int(item_id)}/telegram-login-code", timeout=25)
    if st == 404:
        return "wait", "", "", "⏳ No login code found yet."
    if st in (401, 403):
        return "fail", "", "", _err_msg(d, "Auth error")
    if d.get("errors"):
        msg = _err_msg(d)
        if "not found" in msg.lower() or "не найден" in msg.lower() or "no code" in msg.lower():
            return "wait", "", "", "⏳ No login code received yet."
        return "fail", "", "", msg

    code = ""
    codes = d.get("codes")
    if isinstance(codes, list) and codes:
        first = codes[0]
        code = str(first.get("code") if isinstance(first, dict) else first).strip()
    if not code:
        code = str(d.get("code") or d.get("login_code") or "").strip()
    if not code and isinstance(d.get("data"), dict):
        code = str(d["data"].get("code") or "").strip()

    pw = str(d.get("password") or "").strip()
    if not code:
        return "wait", "", pw, "⏳ Waiting for OTP code on Telegram..."
    return "ok", code, pw, ""
