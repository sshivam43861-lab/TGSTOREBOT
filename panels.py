"""Dynamic custom panel client (Standard SMM v2 API & QuickCodes-compatible panels)."""
import ssl
import time
import aiohttp
import certifi
from db import get_panels, profit_pct, charge, refund, get_balance, orders, smm_orders, utcnow
from flows import with_profit
import notify

_cache = {}


async def _post_form(url, data, timeout=30):
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=timeout),
            connector=aiohttp.TCPConnector(ssl=ssl.create_default_context(cafile=certifi.where())),
        ) as sess:
            async with sess.post(url, data=data) as r:
                return r.status, await r.json(content_type=None)
    except Exception as e:
        return 0, {"error": str(e)}


async def smm_v2_balance(base_url, api_key):
    st, d = await _post_form(base_url, {"key": api_key, "action": "balance"}, timeout=20)
    if isinstance(d, dict) and "balance" in d:
        return True, d.get("balance"), d.get("currency", "")
    err = d.get("error") if isinstance(d, dict) else f"HTTP {st}"
    return False, None, str(err or "Invalid response")


async def smm_v2_services(panel, force=False):
    pid = panel["id"]
    now = time.time()
    c = _cache.get(pid)
    if not force and c and now - c["t"] < 300:
        return c["rows"]
    st, d = await _post_form(panel["base_url"], {"key": panel["api_key"], "action": "services"}, timeout=35)
    if isinstance(d, list):
        _cache[pid] = {"t": now, "rows": d}
        return d
    return c["rows"] if c else None


async def smm_v2_buy(uid, panel, srv, link, qty):
    pct = float(panel.get("profit") or 0.0)
    rate = with_profit(srv.get("rate", 0), pct)
    cost = max(round(rate * qty / 1000.0, 2), 0.01)
    if not await charge(uid, cost):
        return {"kind": "funds", "need": round(cost - await get_balance(uid), 2)}
    st, d = await _post_form(
        panel["base_url"],
        {
            "key": panel["api_key"],
            "action": "add",
            "service": str(srv["service"]),
            "link": link,
            "quantity": int(qty),
        },
        timeout=45,
    )
    if isinstance(d, dict) and d.get("order"):
        oid = d["order"]
        doc = {
            "user_id": uid,
            "panel_id": panel["id"],
            "service_id": str(srv["service"]),
            "service": srv.get("name", f"Service {srv['service']}"),
            "link": link,
            "qty": int(qty),
            "cost": cost,
            "order_id": oid,
            "status": "pending",
            "date": utcnow(),
        }
        await orders.insert_one({"user_id": uid, "type": "smm", "title": doc["service"], "price": cost, "date": utcnow()})
        await smm_orders.insert_one(doc)
        return {"kind": "ok", "order": doc, "balance": await get_balance(uid)}
    await refund(uid, cost)
    err = d.get("error") if isinstance(d, dict) else "Panel order failed"
    return {"kind": "fail", "text": f"❌ {err}"}
