"""Marketplace API client for Server 2 Telegram accounts."""
import asyncio
import ssl
import time
import aiohttp
import certifi
from db import get_lsz_config, profit_pct, get_country_price, get_all_country_prices, get_lsz_extra_inr
from flags import flag_for, country_name_for
from flows import with_profit
import notify

_session = None
_fx_cache = {"t": 0.0, "usd_inr": 88.0, "rub_inr": 0.95, "eur_inr": 92.0}
_balance_id_cache = {"t": 0.0, "id": 327311}

# Comprehensive catalog of Telegram countries with active stock on marketplace
CATALOG_COUNTRIES = [
    ("IN", "India", 10.0),
    ("US", "USA", 9.0),
    ("ID", "Indonesia", 10.0),
    ("NG", "Nigeria", 10.0),
    ("BD", "Bangladesh", 10.0),
    ("PH", "Philippines", 10.0),
    ("CO", "Colombia", 10.0),
    ("UZ", "Uzbekistan", 17.0),
    ("CA", "Canada", 9.0),
    ("BR", "Brazil", 10.0),
    ("KZ", "Kazakhstan", 22.0),
    ("MX", "Mexico", 10.0),
    ("TH", "Thailand", 10.0),
    ("GB", "United Kingdom", 20.0),
    ("CL", "Chile", 10.0),
    ("GH", "Ghana", 13.0),
    ("EG", "Egypt", 11.0),
    ("TR", "Turkey", 21.0),
    ("IR", "Iran", 13.0),
    ("DZ", "Algeria", 11.0),
    ("PL", "Poland", 25.0),
    ("KE", "Kenya", 10.0),
    ("FR", "France", 13.0),
    ("PK", "Pakistan", 11.0),
    ("UA", "Ukraine", 95.0),
    ("VN", "Vietnam", 10.0),
    ("MY", "Malaysia", 11.0),
    ("ES", "Spain", 21.0),
    ("ZA", "South Africa", 13.0),
    ("MA", "Morocco", 13.0),
    ("SA", "Saudi Arabia", 11.0),
    ("AR", "Argentina", 10.0),
    ("DE", "Germany", 31.0),
    ("AE", "UAE", 21.0),
    ("IT", "Italy", 29.0),
    ("NL", "Netherlands", 24.0),
    ("PE", "Peru", 11.0),
    ("IQ", "Iraq", 13.0),
    ("AU", "Australia", 35.0),
    ("SL", "Sierra Leone", 9.0),
]

CATALOG_DICT = {cc: (name, base_inr) for cc, name, base_inr in CATALOG_COUNTRIES}

ALL_LZT_COUNTRIES = [
    "IN", "US", "BD", "NG", "PH", "ID", "CO", "ET", "BR", "CA", "UZ", "KZ", "MX", "YE", "MM",
    "TH", "EG", "CL", "IR", "GH", "GB", "KE", "TR", "DZ", "PL", "FR", "UA", "PK", "MY", "SY",
    "VN", "VE", "ES", "ZA", "NP", "SA", "AR", "LK", "SO", "MA", "IQ", "DE", "CI", "PT", "KH",
    "RO", "AM", "IT", "AE", "UG", "NL", "AF", "PE", "IL", "CM", "CZ", "EE", "GR", "MG", "EC",
    "GE", "CN", "AU", "TN", "MD", "SN", "GT", "AT", "JP", "DO", "BF", "KG", "CU", "AZ", "RW",
    "BO", "CD", "BG", "HU", "TZ", "TJ", "NZ", "NE", "LB", "IE", "SE", "NI", "LY", "HT", "TM",
    "SD", "AO", "LT", "PA", "JO", "ML", "BE", "HR", "SK", "LV", "FI", "BT", "TG", "CG", "ZW",
    "MR", "HN", "PG", "CR", "SV", "BJ", "JM", "SI", "ZM", "GY", "MZ", "RS", "MK", "UY", "DK",
    "AL", "CH", "NA", "PY", "MW", "TW", "MQ", "KR", "DJ", "BA", "MV", "BW", "GN", "BI", "MU",
    "SG", "OM", "MN", "TD", "BN", "QA", "NO", "RE", "GL", "SZ", "HK", "KW", "LA", "PS", "TT",
    "GA", "GM", "FJ", "XK", "LU", "GP", "PR", "LR", "CY", "SL", "BS", "PF", "BH", "MC", "YT",
    "SR", "NC", "SS", "MT", "GG", "IS", "GF", "GU", "ME", "DM", "CF", "TO", "GQ", "CW", "BZ",
    "LS", "BB", "TC", "KI", "LC", "SC", "AG", "VU", "MO", "GD", "KY", "WS", "KN", "TL", "VI",
    "CV", "KM", "VC", "AD", "ST", "VG", "BM", "AW", "GI", "AI", "GW", "SX", "IM", "BQ",
]
_params_cache = {"t": 0.0, "codes": None}
_country_min_cache = {}  # {cc: (inr_cost, ts)}


def _known_base_cost(cc):
    cc_up = str(cc).upper().strip()
    cached = _country_min_cache.get(cc_up)
    if cached and (time.time() - cached[1] < 21600):
        return cached[0]
    entry = CATALOG_DICT.get(cc_up)
    return entry[1] if entry else None


def _catalog_base_cost(cc):
    val = _known_base_cost(cc)
    return val if val is not None else 10.0


def _catalog_name(cc):
    entry = CATALOG_DICT.get(str(cc).upper().strip())
    return entry[0] if entry else country_name_for(cc)


async def get_all_country_codes(force=False):
    now = time.time()
    if not force and _params_cache["codes"] and (now - _params_cache["t"] < 21600):
        return _params_cache["codes"]
    merged = list(ALL_LZT_COUNTRIES)
    seen = set(merged)
    try:
        st, d = await request("GET", "/telegram/params", timeout=10)
        if st == 200 and isinstance(d, dict):
            for p in (d.get("params") or []):
                if isinstance(p, dict) and p.get("name") == "country" and isinstance(p.get("values"), list):
                    live_codes = []
                    for code in p["values"]:
                        c_up = str(code).upper().strip()
                        if len(c_up) == 2 and c_up.isalpha():
                            live_codes.append(c_up)
                    if live_codes:
                        _params_cache["codes"] = live_codes
                        _params_cache["t"] = now
                        return live_codes
    except Exception:
        pass
    for c in merged:
        if c not in seen:
            seen.add(c)
    _params_cache["codes"] = merged
    _params_cache["t"] = now
    return merged



async def _sess():
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=20),
            connector=aiohttp.TCPConnector(
                ssl=ssl.create_default_context(cafile=certifi.where()),
                limit=25,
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
        async with s.get("https://open.er-api.com/v6/latest/USD", timeout=aiohttp.ClientTimeout(total=6)) as r:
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


async def request(method, path, params=None, json=None, timeout=12, token=None, base_url=None):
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
    st, d = await request("GET", "/me", token=token, base_url=base_url, timeout=10)
    if st in (401, 403):
        return False, 0.0, "", _err_msg(d, "Invalid token")
    if st == 0 or d.get("errors"):
        return False, 0.0, "", _err_msg(d)
    u = d.get("user") if isinstance(d.get("user"), dict) else d
    bal = float(u.get("balance") or 0)
    cur = str(u.get("currency") or d.get("currency") or "usd").upper()
    
    # Cache user balance_id for fast-buy
    balances = u.get("balances")
    if isinstance(balances, list) and balances:
        b0 = balances[0]
        if isinstance(b0, dict) and b0.get("balance_id"):
            _balance_id_cache["id"] = int(b0["balance_id"])
            _balance_id_cache["t"] = time.time()
            
    return True, bal, cur, ""


async def _get_balance_id():
    now = time.time()
    if now - _balance_id_cache["t"] < 3600 and _balance_id_cache["id"]:
        return _balance_id_cache["id"]
    st, d = await request("GET", "/me", timeout=8)
    if st == 200 and isinstance(d, dict):
        u = d.get("user") or {}
        bals = u.get("balances") or []
        if bals and isinstance(bals[0], dict) and bals[0].get("balance_id"):
            _balance_id_cache["id"] = int(bals[0]["balance_id"])
            _balance_id_cache["t"] = now
            return _balance_id_cache["id"]
    return _balance_id_cache["id"] or 327311


def _extract_country_code(item):
    raw = str(item.get("telegram_country") or item.get("country") or "").strip()
    if not raw:
        return "XX"
    if len(raw) == 2 and raw.isalpha():
        return raw.upper()
    return raw[:12].upper()


def _normalize_item(item, pct, custom_rate, fx, custom_price=None, base_cost=10.0, extra_inr=30.0, top_cur="usd"):
    iid = item.get("item_id")
    if not iid:
        return None
    lzt_price = float(item.get("price") or 0)
    cur = str(item.get("price_currency") or top_cur or "usd").lower()
    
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
        
    if custom_price is not None and float(custom_price) > 0:
        c_price = float(custom_price)
        margin = max(0.0, c_price - base_cost)
        if inr_cost <= max(base_cost * 1.35, base_cost + 3.5) and inr_cost < c_price:
            sell_inr = round(c_price, 2)
        else:
            sell_inr = max(c_price, round(inr_cost + margin, 2))
    else:
        sell_inr = round(with_profit(inr_cost, pct, whole=True) + float(extra_inr or 0.0), 2)
    cc = _extract_country_code(item)
    cname = country_name_for(cc)
    flag = flag_for(cc if len(cc) == 2 else cname)

    title_lower = str(item.get("title_en") or item.get("title") or "").lower()
    is_prem = bool(item.get("telegram_premium")) or "premium" in title_lower
    has_star = "star" in title_lower or "⭐" in str(item.get("title") or "")
    
    sp = item.get("telegram_spam_block")
    is_spam_bool = (sp == 1 or sp == True or (isinstance(sp, int) and sp > 0) or "spam" in title_lower)
    is_old = "old" in title_lower or "year" in title_lower or "20" in title_lower or "aged" in title_lower
    is_reseller = "reseller" in title_lower or "shop" in title_lower or "store" in title_lower
    is_autolog = "autolog" in title_lower or "logger" in title_lower or "auto" in title_lower or "autoreg" in title_lower

    origin = str(item.get("item_origin") or "Autoreg").strip()
    resale_origin = str(item.get("resale_item_origin") or "").strip()
    last_seen_ts = int(item.get("telegram_last_seen") or 0)
    uploaded_ts = int(item.get("published_date") or 0)

    pw_val = item.get("telegram_password")
    has_2fa_bool = bool(pw_val and pw_val != 0 and pw_val != "0")
    has_email = bool(item.get("telegram_email"))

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
        "reseller": is_reseller,
        "autolog": is_autolog,
        "origin": origin,
        "resale_origin": resale_origin,
        "uploaded_ts": uploaded_ts,
        "last_seen_ts": last_seen_ts,
        "channels": ch_count,
        "groups": grp_count,
        "admin": adm_count,
        "email": has_email,
    }


async def list_countries(force=False):
    pct = await profit_pct("s2")
    extra_inr = await get_lsz_extra_inr()
    custom_prices = await get_all_country_prices()
    codes = await get_all_country_codes(force=force)

    rows = []
    seen = set()
    for cc in codes:
        cc_up = str(cc).upper().strip()
        if not cc_up or cc_up in seen:
            continue
        seen.add(cc_up)
        name = _catalog_name(cc_up)
        fl = flag_for(cc_up if len(cc_up) == 2 else name)
        is_custom = cc_up in custom_prices and custom_prices[cc_up] > 0
        base_inr = _known_base_cost(cc_up)
        if is_custom:
            sell_inr = round(float(custom_prices[cc_up]), 2)
        elif base_inr is not None:
            sell_inr = round(with_profit(base_inr, pct, whole=True) + float(extra_inr or 0.0), 2)
        else:
            sell_inr = None
        rows.append({
            "country_code": cc_up,
            "name": f"{fl} {name}",
            "country_name": name,
            "my_price": sell_inr,
            "stock": "Live",
            "is_custom": is_custom,
        })
    rows.sort(key=lambda r: (r["country_name"].lower(), r["country_code"]))
    return rows, None


async def country_listings(cc, page=1, cat="all"):
    _, _, custom_rate = await get_lsz_config()
    pct = await profit_pct("s2")
    extra_inr = await get_lsz_extra_inr()
    fx = await _fx_rates()

    cc_upper = str(cc).upper().strip()
    custom_price = await get_country_price(cc_upper)
    base_cost = _catalog_base_cost(cc_upper)

    params = {"country[]": cc_upper, "order_by": "price_to_up", "page": int(page or 1)}
    if cat == "nonspam":
        params["spam"] = "no"
    elif cat == "spam":
        params["spam"] = "yes"
    elif cat == "premium":
        params["premium"] = "yes"
    elif cat == "star":
        params["min_stars"] = 1
    elif cat == "old":
        params["session_age"] = 30
        params["session_age_period"] = "day"
    elif cat == "reseller":
        params["origin[]"] = "resale"
    elif cat == "autolog":
        params["origin[]"] = "autoreg"

    st, d = await request("GET", "/telegram", params=params, timeout=12)
    if st in (401, 403):
        return None, 0, False, _err_msg(d, "Auth error")
    if st == 0 or not isinstance(d, dict) or d.get("errors"):
        return None, 0, False, _err_msg(d)

    top_cur = str(d.get("currency") or "usd").lower()
    raw_items = d.get("items") or []
    total_items = int(d.get("totalItems") or len(raw_items))
    has_next = bool(d.get("hasNextPage"))

    out = []
    seen = set()
    for it in raw_items:
        norm = _normalize_item(
            it, pct, custom_rate, fx,
            custom_price=custom_price, base_cost=base_cost, extra_inr=extra_inr, top_cur=top_cur
        )
        if norm and norm["item_id"] not in seen and norm["my_price"] > 0:
            seen.add(norm["item_id"])
            out.append(norm)
    out.sort(key=lambda x: x["my_price"])

    if int(page or 1) == 1 and cat == "all" and out:
        _country_min_cache[cc_upper] = (out[0]["inr_cost"], time.time())

    return out, total_items, has_next, None


async def items_for_country(cc, page=1, cat="all"):
    out, _total, _has_next, err = await country_listings(cc, page=page, cat=cat)
    return out, err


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
    bal_id = await _get_balance_id()
    payload = {"price": float(expected_lzt_price)}
    if bal_id:
        payload["balance_id"] = int(bal_id)

    st, d = await request(
        "POST",
        f"/{int(item_id)}/fast-buy",
        json=payload,
        timeout=30,
    )
    if st in (401, 403):
        msg = _err_msg(d, "Server 2 auth error")
        await notify.alert_admins(f"🚨 <b>Marketplace token error:</b> <code>{msg}</code>", key="lsz:auth")
        return False, None, msg
    if st >= 400 or d.get("errors"):
        msg = _err_msg(d, "Purchase failed on Server 2")
        if "balance" in msg.lower() or "money" in msg.lower() or "недостаточно" in msg.lower():
            await notify.alert_admins(f"🚨 <b>Marketplace wallet low!</b> {msg}", key="lsz:funds")
            return False, None, "⚠️ Server balance low. Please recharge your wallet."
        return False, None, msg

    item = d.get("item") if isinstance(d.get("item"), dict) else {}
    phone, pw, raw = _extract_login_fields(item)
    if not phone:
        _, det = await request("GET", f"/{int(item_id)}", timeout=15)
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
    st, d = await request("GET", f"/{int(item_id)}/telegram-login-code", timeout=20)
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

async def get_item(item_id):
    _, _, custom_rate = await get_lsz_config()
    pct = await profit_pct("s2")
    extra_inr = await get_lsz_extra_inr()
    fx = await _fx_rates()

    st, d = await request("GET", f"/{int(item_id)}", timeout=10)
    if st == 200 and isinstance(d, dict):
        item = d.get("item") or d
        top_cur = str(d.get("currency") or "usd").lower()
        cc = _extract_country_code(item)
        custom_price = await get_country_price(cc)
        base_cost = _catalog_base_cost(cc)
        return _normalize_item(
            item, pct, custom_rate, fx,
            custom_price=custom_price, base_cost=base_cost, extra_inr=extra_inr, top_cur=top_cur
        )
    return None
