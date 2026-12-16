"""Buy Telegram account -> Server 1 (Direct Admin Stock) & Server 2 (LSZ Market / API Panel)."""
import hashlib
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery
from bson import ObjectId
from db import service_on, get_balance, tg_stock, charge, refund, orders, get_tg_api, get_settings, utcnow
import tg_session
import lzt
from qc import get_api_base
from flows import s2_view, buy_tg, tg_code
from flags import flag_for, strip_flags
from notify import log_number_purchased, log_otp_received, alert_admins
from utils import B, KB, esc, fmt_curr, fmt_short, edit, is_spamming, chunk

router = Router()

TITLE = "🚀 Telegram Accounts"
PER_PAGE, PER_ROW = 24, 2
LINE = "━━━━━━━━━━━━━━━━━━━━━"


class TGState(StatesGroup):
    waiting_s1_search = State()
    waiting_s2_search = State()


# ==================== Server 1 (Admin Local Stock) ====================

def _s1_key_id(country, price):
    return hashlib.sha1(f"{str(country).strip().lower()}|{float(price):.2f}".encode()).hexdigest()[:10]


async def _local_stock_rows():
    unsold = await tg_stock.find({"sold": {"$ne": True}}).to_list(500)
    grouped = {}
    for item in unsold:
        country = str(item.get("country") or "Other").strip()
        price = round(float(item.get("price") or 0), 2)
        kid = _s1_key_id(country, price)
        if kid not in grouped:
            grouped[kid] = {
                "key_id": kid,
                "name": country,
                "my_price": price,
                "stock": 0,
                "country_key": country,
            }
        grouped[kid]["stock"] += 1
    return sorted(grouped.values(), key=lambda r: (r["my_price"], r["name"].lower()))


async def show_s1_menu(target, uid, page=0, query=None):
    rows = await _local_stock_rows()
    bal = fmt_curr(await get_balance(uid))
    if not rows:
        return await edit(
            target,
            f"🖥️ <b>Server 1 — Direct Accounts</b>\n{LINE}\n"
            f"💰 <b>Your Balance:</b> {bal}\n\n"
            "📭 <b>No direct accounts in stock right now.</b>\n"
            "<i>Try 🌐 Server 2 or check back soon!</i>",
            KB(
                [B("🌐 Switch to Server 2", "tg:s2:0", style="primary")],
                [B("⬅️ Server Selection", "buy", style="primary"), B("🏠 Main Menu", "back_main", style="primary")],
            ),
        )
    if query:
        q = query.lower().strip()
        rows = [
            r for r in rows
            if q in str(r["name"]).lower() or q in flag_for(strip_flags(r["name"]))
        ]
        if not rows:
            return await edit(
                target,
                f"❌ <b>No Server 1 accounts found for:</b> <code>{esc(query)}</code>",
                KB([B("🔎 Search Again", "s1:search", style="primary")], [B("⬅️ Back to Server 1", "tg:s1:0", style="primary")]),
            )
    pages = (len(rows) - 1) // PER_PAGE + 1
    page = max(0, min(page, pages - 1))
    btns = []
    for r in rows[page * PER_PAGE:(page + 1) * PER_PAGE]:
        fl = flag_for(strip_flags(r["name"]))
        nm = strip_flags(r["name"]) or r["name"]
        label = f"{fl} {nm[:18]} · {fmt_short(r['my_price'])} ({r['stock']})"
        btns.append(B(label[:64], f"s1:country:{r['key_id']}"))
    kb_rows = chunk(btns, PER_ROW)
    if pages > 1 and not query:
        nums = [B(f"[{p + 1}]" if p == page else str(p + 1), f"tg:s1:{p}") for p in range(pages)]
        kb_rows += chunk(nums, 8)
    kb_rows.append([B("🔎 Search Country", "s1:search", style="primary"), B("🌐 Server 2", "tg:s2:0", style="primary")])
    kb_rows.append([B("⬅️ Server List", "buy", style="primary"), B("🏠 Main Menu", "back_main", style="primary")])
    head = f"🔍 <b>Server 1 Search:</b> <code>{esc(query)}</code>" if query else "🖥️ <b>Server 1 — Direct Accounts</b>"
    text = (
        f"💰 <b>Your Balance:</b> {bal}\n{head}\n{LINE}\n"
        f"<b>📄 Page:</b> {page + 1}/{pages} · <i>Real verified accounts added by admin</i>\n{LINE}\n"
        "<i>Select a country to buy:</i>"
    )
    await edit(target, text, KB(*kb_rows))


# ==================== Server 2 (LSZ Market + QC fallback) ====================

async def _qc_s2_ready():
    base = await get_api_base()
    if not base:
        return False
    s = await get_settings()
    return bool((s.get("api_keys") or {}).get("s2"))


async def show_s2_menu(target, uid, page=0, query=None):
    bal = fmt_curr(await get_balance(uid))
    if await lzt.is_configured():
        rows, err = await lzt.list_countries()
        if rows is None:
            return await edit(
                target,
                f"🌐 <b>Server 2 — Instant Accounts</b>\n{LINE}\n"
                f"⚠️ <b>Temporarily unavailable:</b> <i>{esc(err or 'Try again in a few seconds')}</i>",
                KB([B("🔄 Retry", "tg:s2:0", style="success")], [B("🖥️ Try Server 1", "tg:s1:0", style="primary")], [B("🏠 Main Menu", "back_main", style="primary")]),
            )
        if not rows:
            return await edit(
                target,
                f"🌐 <b>Server 2 — Instant Accounts</b>\n{LINE}\n📭 <b>No accounts listed right now.</b>",
                KB([B("🔄 Refresh", "tg:s2:0", style="primary")], [B("🖥️ Server 1", "tg:s1:0", style="success")], [B("🏠 Main Menu", "back_main", style="primary")]),
            )
        if query:
            q = query.lower().strip()
            rows = [
                r for r in rows
                if q in str(r["country_code"]).lower() or q in str(r["country_name"]).lower() or q in str(r["name"]).lower()
            ]
            if not rows:
                return await edit(
                    target,
                    f"❌ <b>No Server 2 countries found for:</b> <code>{esc(query)}</code>",
                    KB([B("🔎 Search Again", "s2:search", style="primary")], [B("⬅️ Back to Server 2", "tg:s2:0", style="primary")]),
                )
        CTY_PER_PAGE = 10
        pages = (len(rows) - 1) // CTY_PER_PAGE + 1
        page = max(0, min(page, pages - 1))
        btns = []
        for r in rows[page * CTY_PER_PAGE:(page + 1) * CTY_PER_PAGE]:
            p_lbl = fmt_short(r['my_price']) if r.get('my_price') is not None else "Live"
            label = f"{r['name'][:18]} · {p_lbl}"
            btns.append(B(label[:64], f"s2:country:{r['country_code']}:all:0"))
        kb_rows = chunk(btns, 2)
        if pages > 1:
            nav = []
            if page > 0:
                nav.append(B("⬅️ Prev", f"tg:s2:{page - 1}"))
            nav.append(B(f"{page + 1}/{pages}", "s2:noop"))
            if page < pages - 1:
                nav.append(B("Next ➡️", f"tg:s2:{page + 1}"))
            kb_rows.append(nav)
        kb_rows.append([B("🔎 Search Country", "s2:search", style="primary"), B("🖥️ Server 1", "tg:s1:0", style="primary")])
        kb_rows.append([B("⬅️ Server List", "buy", style="primary"), B("🏠 Main Menu", "back_main", style="primary")])
        head = f"🔍 <b>Server 2 Search:</b> <code>{esc(query)}</code>" if query else "🌐 <b>Server 2 — Instant Accounts</b>"
        text = (
            f"💰 <b>Your Balance:</b> {bal}\n{head}\n{LINE}\n"
            f"<b>📄 Page:</b> {page + 1}/{pages} · <i>{len(rows)} Countries (A–Z)</i>\n{LINE}\n"
            "<i>Select a country to view available accounts:</i>"
        )
        return await edit(target, text, KB(*kb_rows))

    # Optional fallback if QuickCodes S2 is configured
    if await _qc_s2_ready():
        rows = await s2_view()
        if not rows:
            return await edit(target, "❌ <b>Server 2 is temporarily unavailable.</b>", KB([B("🖥️ Server 1", "tg:s1:0", style="success")], [B("🏠 Main Menu", "back_main", style="primary")]))
        if query:
            q = query.lower().strip()
            rows = [r for r in rows if q in str(r.get("country_code") or "").lower() or q in str(r.get("name") or "").lower()]
        if not rows:
            return await edit(target, f"❌ <b>No countries found for:</b> <code>{esc(query)}</code>", KB([B("⬅️ Back to Server 2", "tg:s2:0", style="primary")]))
        pages = (len(rows) - 1) // PER_PAGE + 1
        page = max(0, min(page, pages - 1))
        btns = [
            B(f"{'❌ ' if int(r.get('stock') or 0) <= 0 else ''}{r.get('name', r['country_code'])}|{fmt_short(r['my_price'])}"[:64], f"qc2:country:{r['country_code']}")
            for r in rows[page * PER_PAGE:(page + 1) * PER_PAGE]
        ]
        kb_rows = chunk(btns, PER_ROW)
        if pages > 1 and not query:
            kb_rows += chunk([B(f"[{p + 1}]" if p == page else str(p + 1), f"tg:s2:{p}") for p in range(pages)], 8)
        kb_rows.append([B("🔎 Search Country", "s2:search", style="primary"), B("🖥️ Server 1", "tg:s1:0", style="primary")])
        kb_rows.append([B("⬅️ Server List", "buy", style="primary"), B("🏠 Main Menu", "back_main", style="primary")])
        return await edit(
            target,
            f"💰 <b>Your Balance:</b> {bal}\n🌐 <b>Server 2 — API Panel</b>\n{LINE}\n<b>📄 Page:</b> {page + 1}/{pages}",
            KB(*kb_rows),
        )

    await alert_admins(
        "🔔 <b>Server 2 (LSZ Market) is not configured yet.</b>\n"
        "Go to <b>/admin → 🌐 LSZ Market (Server 2)</b> and set your LSZ API Token so users can buy from Server 2.",
        key="lsz_not_set",
        every=3600,
    )
    await edit(
        target,
        f"🌐 <b>Server 2 — Instant Accounts</b>\n{LINE}\n"
        "⚠️ <b>Server 2 is currently being set up by admin.</b>\n\n"
        "<i>Meanwhile, you can purchase verified accounts from 🖥️ Server 1!</i>",
        KB([B("🖥️ Open Server 1 (Direct Accounts)", "tg:s1:0", style="success")], [B("🏠 Main Menu", "back_main", style="primary")]),
    )


# ==================== Server Selector Entry ====================

async def gate(cq):
    if not await service_on("tg"):
        await cq.answer("⚠️ Telegram accounts are under maintenance. Please try again later!", show_alert=True)
        return False
    return True


@router.callback_query(F.data == "buy")
async def entry(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not await gate(cq):
        return
    await cq.answer()
    bal = fmt_curr(await get_balance(cq.from_user.id))
    s1_count = await tg_stock.count_documents({"sold": {"$ne": True}})
    lsz_on = await lzt.is_configured()
    qc_on = await _qc_s2_ready()
    s2_status = "Live Panel" if lsz_on else ("API Panel" if qc_on else "Setup Pending")
    text = (
        f"<b>{TITLE}</b>\n{LINE}\n"
        f"💰 <b>Your Balance:</b> {bal}\n{LINE}\n"
        f"🖥️ <b>Server 1 (Direct Stock):</b> <b>{s1_count}</b> account(s) ready\n"
        f"<i>• Admin's own verified Telegram accounts with instant bot OTP &amp; 2FA info</i>\n\n"
        f"🌐 <b>Server 2 (Instant Accounts):</b> <i>{s2_status}</i>\n"
        f"<i>• Live global marketplace accounts with automatic purchase &amp; login OTP</i>\n{LINE}\n"
        "👇 <b>Choose a server to continue:</b>"
    )
    kb = KB(
        [B(f"🖥️ Server 1 · Direct Stock ({s1_count})", "tg:s1:0", style="success")],
        [B("🌐 Server 2 · Instant Accounts", "tg:s2:0", style="primary")],
        [B("🏠 Main Menu", "back_main", style="primary")],
    )
    await edit(cq, text, kb)


# ==================== Server 1 Handlers ====================

@router.callback_query(F.data.startswith("tg:s1:"))
async def s1_page(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not await gate(cq):
        return
    await cq.answer()
    await show_s1_menu(cq, cq.from_user.id, int(cq.data.split(":")[2]))


@router.callback_query(F.data == "s1:search")
async def s1_search_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(TGState.waiting_s1_search)
    await edit(
        cq,
        f"🔎 <b>Search Server 1 Stock</b>\n{LINE}\nSend a country name (example: <code>India</code>, <code>USA</code>):",
        KB([B("⬅️ Back to Server 1", "tg:s1:0", style="primary")]),
    )


@router.message(StateFilter(TGState.waiting_s1_search), F.text, ~F.text.startswith("/"))
async def s1_search_run(msg: Message, state: FSMContext):
    await state.clear()
    if not await service_on("tg"):
        return
    await show_s1_menu(msg, msg.from_user.id, 0, query=msg.text.strip())


@router.callback_query(F.data.startswith("s1:country:"))
async def s1_country_detail(cq: CallbackQuery):
    if not await gate(cq):
        return
    kid = cq.data.split(":", 2)[2]
    rows = await _local_stock_rows()
    row = next((r for r in rows if r["key_id"] == kid), None)
    if not row:
        return await cq.answer("❌ This stock is no longer available.", show_alert=True)
    await cq.answer()
    bal = await get_balance(cq.from_user.id)
    price = row["my_price"]
    fl = flag_for(strip_flags(row["name"]))
    text = (
        f"🖥️ <b>Server 1 — Purchase</b>\n{LINE}\n"
        f"<blockquote><b>🌍 Country:</b> {fl} {esc(row['name'])}\n"
        f"<b>📊 Stock:</b> {row['stock']} account(s)\n"
        f"<b>🏷️ Price:</b> {fmt_short(price)}</blockquote>\n{LINE}\n"
        f"💰 <b>Your Balance:</b> {fmt_curr(bal)}\n"
    )
    if bal < price:
        text += f"\n❌ <b>Insufficient Balance!</b>\n<i>Shortage: {fmt_curr(price - bal)}</i>"
        kb = KB(
            [B("💳 Deposit Money (UPI)", "recharge", style="success")],
            [B("⬅️ Back to Server 1", "tg:s1:0", style="primary")],
            [B("🏠 Main Menu", "back_main", style="primary")],
        )
    else:
        text += "\n✅ <b>Ready to purchase?</b>"
        kb = KB(
            [B(f"🛒 Buy for {fmt_short(price)}", f"s1:confirm:{kid}:{price:.2f}", style="success")],
            [B("⬅️ Back to Server 1", "tg:s1:0", style="primary")],
            [B("🏠 Main Menu", "back_main", style="primary")],
        )
    await edit(cq, text, kb)


@router.callback_query(F.data.startswith("s1:confirm:"))
async def s1_confirm(cq: CallbackQuery):
    if not await gate(cq):
        return
    if is_spamming(cq.from_user.id, "s1buy", 4):
        return await cq.answer("⏳ Please wait a few seconds...", show_alert=True)
    _, _, kid, _shown = cq.data.split(":", 3)
    await cq.answer("🔄 Processing purchase...")
    rows = await _local_stock_rows()
    row = next((r for r in rows if r["key_id"] == kid), None)
    if not row:
        return await edit(cq, "❌ <b>Stock sold out.</b>", KB([B("⬅️ Back to Server 1", "tg:s1:0", style="primary")]))
    price = row["my_price"]
    if not await charge(cq.from_user.id, price):
        need = round(price - await get_balance(cq.from_user.id), 2)
        return await edit(
            cq,
            f"❌ <b>Insufficient Balance!</b>\n<i>Shortage: {fmt_curr(need)}</i>",
            KB([B("💳 Deposit Money (UPI)", "recharge", style="success")], [B("⬅️ Back to Server 1", "tg:s1:0", style="primary")]),
        )
    acc = await tg_stock.find_one_and_update(
        {"country": row["country_key"], "price": price, "sold": {"$ne": True}},
        {"$set": {"sold": True, "sold_to": cq.from_user.id, "sold_at": utcnow()}},
    )
    if not acc:
        await refund(cq.from_user.id, price)
        return await edit(cq, "❌ <b>Stock just sold out. You were not charged.</b>", KB([B("⬅️ Back to Server 1", "tg:s1:0", style="primary")]))

    pw = acc.get("password") or ""
    has_sess = bool(acc.get("session"))
    order = {
        "user_id": cq.from_user.id,
        "type": "tg",
        "server": "s1",
        "category": "Fresh Account",
        "country": row["name"],
        "title": f"Telegram · {row['name']}",
        "number": acc["number"],
        "session": acc.get("session") or "",
        "password": pw,
        "details": acc.get("details") or "",
        "price": price,
        "date": utcnow(),
    }
    ins = await orders.insert_one(order)
    oid = str(ins.inserted_id)
    await log_number_purchased(cq.from_user.id, "Fresh Account", row["name"], acc["number"], price)
    bal = await get_balance(cq.from_user.id)
    twofa_line = (
        f"\n🔐 <b>2-Step Password:</b> <code>{esc(pw)}</code>"
        if pw
        else (
            "\n🔓 <b>2-Step Verification:</b> None (Direct Login)"
            if has_sess
            else (f"\n🔐 <b>Details:</b> <code>{esc(acc.get('details'))}</code>" if acc.get("details") else "")
        )
    )
    btns = []
    if has_sess:
        btns.append([B("📩 Get OTP", f"tg:otp:{oid}", style="success"), B("📋 Copy Number", copy=acc["number"])])
    else:
        btns.append([B("📋 Copy Number", copy=acc["number"])])
    if pw:
        btns.append([B("🔑 Copy 2FA Pass", copy=pw)])
    btns.append([B("🏠 Main Menu", "back_main", style="primary")])
    hint = "\n\n<i>1. Login with this number in Telegram.\n2. Tap <b>Get OTP</b> below to receive the real login code.</i>" if has_sess else ""
    await edit(
        cq,
        f"<pre>✅ Purchased Successfully!</pre>\n{LINE}\n"
        f"<b>🖥️ Server:</b> Server 1 (Direct)\n"
        f"<b>🌍 Country:</b> {esc(row['name'])}\n"
        f"<b>📞 Number:</b> <code>{esc(acc['number'])}</code>{twofa_line}\n"
        f"<b>🏷️ Price:</b> {fmt_short(price)}\n"
        f"<b>💸 Balance:</b> {fmt_curr(bal)}{hint}",
        KB(*btns),
    )


# ==================== Server 2 Handlers (LSZ Market + QC fallback) ====================

@router.callback_query(F.data.startswith("tg:s2:"))
async def s2_page(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not await gate(cq):
        return
    await cq.answer()
    await edit(cq, "⏳ <i>Loading Server 2 accounts...</i>")
    await show_s2_menu(cq, cq.from_user.id, int(cq.data.split(":")[2]))


@router.callback_query(F.data == "s2:search")
async def s2_search_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(TGState.waiting_s2_search)
    await edit(
        cq,
        f"🔎 <b>Search Server 2 Countries</b>\n{LINE}\n"
        "<i>Send country code (e.g. <code>US</code>, <code>IN</code>) or country name:</i>",
        KB([B("⬅️ Back to Server 2", "tg:s2:0", style="primary")]),
    )


@router.message(StateFilter(TGState.waiting_s2_search), F.text, ~F.text.startswith("/"))
async def s2_search_run(msg: Message, state: FSMContext):
    await state.clear()
    if not await service_on("tg"):
        return
    await show_s2_menu(msg, msg.from_user.id, 0, query=msg.text.strip())


@router.callback_query(F.data.startswith("s2:country:"))
async def s2_country_items(cq: CallbackQuery):
    if not await gate(cq):
        return
    parts = cq.data.split(":")
    cc = parts[2].upper()
    cat = parts[3] if len(parts) > 3 else "all"
    try:
        acc_page = int(parts[4]) if len(parts) > 4 else 0
    except (ValueError, IndexError):
        acc_page = 0
    acc_page = max(0, acc_page)

    await cq.answer()
    await edit(cq, "⏳ <i>Fetching live Server 2 listings...</i>")

    PER_ACC_PAGE = 8
    lzt_api_page = (acc_page // 5) + 1
    local_page = acc_page % 5

    items, total_items, has_next, err = await lzt.country_listings(cc, page=lzt_api_page, cat=cat)
    if items is None:
        return await edit(cq, f"⚠️ <b>Could not load listings:</b> {esc(err)}", KB([B("⬅️ Back", "tg:s2:0", style="primary")]))
    if not items and cat == "all" and acc_page == 0:
        return await edit(cq, "📭 <b>Out of stock for this country right now.</b>", KB([B("⬅️ Back", "tg:s2:0", style="primary")]))

    bal = fmt_curr(await get_balance(cq.from_user.id))
    cname = lzt._catalog_name(cc)
    cflag = lzt.flag_for(cc)

    kb_rows = []
    if items:
        cheapest = items[0]
        kb_rows.append(
            [B(f"⚡ Instant Buy Cheapest · {fmt_short(cheapest['my_price'])} (${cheapest.get('lzt_price', 0)})", f"s2:item:{cheapest['item_id']}:{cat}:{acc_page}", style="success")]
        )

    def _c(name, key):
        return B(f"{'✅ ' if cat == key else ''}{name}", f"s2:country:{cc}:{key}:0", style="success" if cat == key else "primary")

    kb_rows.append([_c("All", "all"), _c("Non-Spam", "nonspam"), _c("Spam", "spam")])
    kb_rows.append([_c("Premium", "premium"), _c("Star ⭐", "star"), _c("Old 📅", "old")])
    kb_rows.append([_c("Reseller", "reseller"), _c("AutoLogger", "autolog")])

    if not items:
        return await edit(
            cq,
            f"🌐 <b>Server 2 · {cflag} {esc(cname)}</b>\n{LINE}\n"
            f"💰 <b>Your Balance:</b> {bal}\n"
            f"📦 <b>Category:</b> <code>{cat.upper()}</code>\n{LINE}\n"
            "<i>No accounts found in this filter right now.</i>",
            KB(*kb_rows, [B("🔄 Show All Accounts", f"s2:country:{cc}:all:0", style="success")], [B("⬅️ Back", "tg:s2:0", style="primary")]),
        )

    total_pages = max(1, (total_items + PER_ACC_PAGE - 1) // PER_ACC_PAGE)
    shown_items = items[local_page * PER_ACC_PAGE : (local_page + 1) * PER_ACC_PAGE]
    if not shown_items and items:
        local_page = max(0, (len(items) - 1) // PER_ACC_PAGE)
        shown_items = items[local_page * PER_ACC_PAGE : (local_page + 1) * PER_ACC_PAGE]

    for it in shown_items:
        sec = "🔐 2FA" if it["has_2fa"] else "🔓 No 2FA"
        tags = []
        if it["premium"]: tags.append("Prem")
        if it["star"]: tags.append("⭐")
        if it["spam_block"]: tags.append("Spam")
        if it["old"]: tags.append("Old")
        if it["reseller"]: tags.append("Reseller")
        if it["autolog"]: tags.append("AutoLog")
        tag_str = " · " + " ".join(tags) if tags else ""
        lbl = f"{fmt_short(it['my_price'])} (${it.get('lzt_price', 0)}) · {sec}{tag_str}"
        kb_rows.append([B(lbl[:64], f"s2:item:{it['item_id']}:{cat}:{acc_page}")])

    has_more = (acc_page + 1 < total_pages) and (((local_page + 1) * PER_ACC_PAGE < len(items)) or has_next)
    if acc_page > 0 or has_more:
        nav = []
        if acc_page > 0:
            nav.append(B("⬅️ Prev", f"s2:country:{cc}:{cat}:{acc_page - 1}"))
        nav.append(B(f"{acc_page + 1}/{total_pages}", "s2:noop"))
        if has_more:
            nav.append(B("Next ➡️", f"s2:country:{cc}:{cat}:{acc_page + 1}"))
        kb_rows.append(nav)

    kb_rows.append([B("🔄 Refresh", f"s2:country:{cc}:{cat}:{acc_page}"), B("⬅️ Back", "tg:s2:0", style="primary")])
    text = (
        f"🌐 <b>Server 2 · {cflag} {esc(cname)}</b>\n{LINE}\n"
        f"💰 <b>Your Balance:</b> {bal}\n"
        f"📦 <b>Showing:</b> <code>{cat.upper()}</code> ({total_items:,} available · Page {acc_page + 1}/{total_pages})\n{LINE}\n"
        "<i>Select category filter or pick an account below:</i>"
    )
    await edit(cq, text, KB(*kb_rows))


@router.callback_query(F.data.startswith("s2:item:"))
async def s2_item_preview(cq: CallbackQuery):
    if not await gate(cq):
        return
    parts = cq.data.split(":")
    iid = int(parts[2])
    back_cat = parts[3] if len(parts) > 3 else "all"
    back_page = int(parts[4]) if len(parts) > 4 else 0

    it = await lzt.get_item(iid)
    if not it:
        return await cq.answer("❌ Listing sold out or refreshed. Pick another!", show_alert=True)
    await cq.answer()
    price = it["my_price"]

    import time
    def _time_ago(ts):
        if not ts: return "N/A"
        diff = int(time.time() - ts)
        if diff < 60: return "just now"
        if diff < 3600: return f"{diff // 60}m ago"
        if diff < 86400: return f"{diff // 3600}h ago"
        return f"{diff // 86400}d ago"

    origin_str = it.get("origin") or "Autoreg"
    resale_str = f"\nResale Origin : {esc(it.get('resale_origin'))}" if it.get("resale_origin") else ""
    uploaded_str = f"{time.strftime('%d %b %Y', time.gmtime(it['uploaded_ts']))} ({_time_ago(it['uploaded_ts'])})" if it.get("uploaded_ts") else "N/A"
    last_seen_str = _time_ago(it.get("last_seen_ts"))

    text = (
        "<b>ACCOUNT DETAILS</b>\n"
        f"{LINE}\n\n"
        f"<b>Country</b>     : {it['flag']} {esc(it['country_name'])} ({it['country_code']})\n"
        f"<b>Price</b>       : {fmt_short(price)} (${it.get('lzt_price', 0)})\n"
        f"<b>Origin</b>      : {esc(origin_str)}{resale_str}\n\n"
        f"<b>Uploaded</b>    : {uploaded_str}\n"
        f"<b>Last Seen</b>   : {last_seen_str}\n"
        f"{LINE}\n\n"
        f"<b>Premium</b>     : {'Yes' if it['premium'] else 'No'}\n"
        f"<b>Groups/Ch</b>   : {it['channels']} Ch | {it['groups']} Grp | {it['admin']} Adm\n"
        f"<b>Spam</b>        : {'Yes' if it['spam_block'] else 'No'}\n"
        f"<b>2FA</b>         : {'Yes' if it['has_2fa'] else 'No'}\n"
        f"<b>Email</b>       : {'Yes' if it.get('email') else 'No'}\n"
        f"{LINE}"
    )
    kb = KB(
        [B(f"Buy {fmt_short(price)} (${it.get('lzt_price', 0)})", f"s2:confirm:{iid}", style="success")],
        [B("⬅️ Back", f"s2:country:{it['country_code']}:{back_cat}:{back_page}", style="primary"), B("🔄 Refresh", f"s2:item:{iid}:{back_cat}:{back_page}", style="success")],
    )
    await edit(cq, text, kb)


async def _execute_lsz_buy(cq: CallbackQuery, candidates):
    uid = cq.from_user.id
    last_err = "Sold out"
    for it in candidates[:2]:
        price = it["my_price"]
        if not await charge(uid, price):
            need = round(price - await get_balance(uid), 2)
            return await edit(
                cq,
                f"❌ <b>Insufficient Balance!</b>\n<i>Shortage: {fmt_curr(need)}</i>",
                KB([B("💳 Deposit Money (UPI)", "recharge", style="success")], [B("⬅️ Back to Server 2", "tg:s2:0", style="primary")]),
            )
        ok, res, err = await lzt.buy_item(it["item_id"], it["lzt_price"])
        if not ok:
            await refund(uid, price)
            last_err = err
            continue
        pw = res.get("password") or ""
        country_label = f"{it['country_name']}"
        order = {
            "user_id": uid,
            "type": "tg",
            "server": "lsz",
            "category": "Fresh Account",
            "country": country_label,
            "lsz_item_id": res["item_id"],
            "title": f"Telegram · {country_label}",
            "number": res["phone"],
            "password": pw,
            "session": res.get("raw") or "",
            "price": price,
            "date": utcnow(),
        }
        ins = await orders.insert_one(order)
        oid = str(ins.inserted_id)
        await log_number_purchased(uid, "Fresh Account", country_label, res["phone"], price)
        bal = await get_balance(uid)
        twofa_line = f"\n🔐 <b>2-Step Password:</b> <code>{esc(pw)}</code>" if pw else "\n🔓 <b>2-Step Verification:</b> None (Direct Login)"
        btns = [
            [B("📩 Get OTP", f"lsz:otp:{oid}", style="success"), B("📋 Copy Number", copy=res["phone"])],
        ]
        if pw:
            btns.append([B("🔑 Copy 2FA Pass", copy=pw)])
        btns.append([B("🏠 Main Menu", "back_main", style="primary")])
        return await edit(
            cq,
            f"<pre>✅ Purchased Successfully!</pre>\n{LINE}\n"
            f"<b>🌐 Server:</b> Server 2\n"
            f"<b>🌍 Country:</b> {it['flag']} {esc(country_label)}\n"
            f"<b>📞 Number:</b> <code>{esc(res['phone'])}</code>{twofa_line}\n"
            f"<b>🏷️ Price:</b> {fmt_short(price)} (${it.get('lzt_price', 0)})\n"
            f"<b>💸 Balance:</b> {fmt_curr(bal)}\n{LINE}\n"
            "<i>1. Request login OTP in Telegram using this number.\n2. Tap <b>Get OTP</b> below to receive the code.</i>",
            KB(*btns),
        )
    await edit(
        cq,
        f"❌ <b>Purchase Failed:</b>\n<i>{esc(last_err)}</i>\n<i>You were not charged.</i>",
        KB([B("🔄 Try Again", "tg:s2:0", style="primary")], [B("🏠 Main Menu", "back_main", style="primary")]),
    )


@router.callback_query(F.data.startswith("s2:quick:"))
async def s2_quick_buy(cq: CallbackQuery):
    if not await gate(cq):
        return
    if is_spamming(cq.from_user.id, "lszbuy", 5):
        return await cq.answer("⏳ Purchase processing... Please wait 5s", show_alert=True)
    cc = cq.data.split(":", 2)[2].upper()
    await cq.answer("🔄 Buying cheapest account...")
    await edit(cq, "<b>🔄 Processing Server 2 Purchase...</b>\n<i>Locking cheapest live account...</i>")
    items, err = await lzt.items_for_country(cc, page=1)
    if not items:
        return await edit(cq, f"❌ <b>No accounts left:</b> {esc(err or 'Out of stock')}", KB([B("⬅️ Back", "tg:s2:0", style="primary")]))
    await _execute_lsz_buy(cq, items)


@router.callback_query(F.data.startswith("s2:confirm:"))
async def s2_confirm_buy(cq: CallbackQuery):
    if not await gate(cq):
        return
    if is_spamming(cq.from_user.id, "lszbuy", 5):
        return await cq.answer("⏳ Purchase processing... Please wait 5s", show_alert=True)
    iid = int(cq.data.split(":", 2)[2])
    await cq.answer("🔄 Buying account...")
    await edit(cq, "<b>🔄 Processing Server 2 Purchase...</b>\n<i>Connecting to Server 2...</i>")
    it = await lzt.get_item(iid)
    if not it:
        return await edit(cq, "❌ <b>Account already sold. Pick another listing.</b>", KB([B("⬅️ Back", "tg:s2:0", style="primary")]))
    await _execute_lsz_buy(cq, [it])



@router.callback_query(F.data.startswith("lsz:otp:"))
async def get_lsz_otp(cq: CallbackQuery):
    if is_spamming(cq.from_user.id, "lszotp", 3):
        return await cq.answer("⏳ Checking OTP, wait 3s...", show_alert=True)
    oid_str = cq.data.split(":", 2)[2]
    try:
        oid = ObjectId(oid_str)
    except Exception:
        return await cq.answer("❌ Order not found.", show_alert=True)
    o = await orders.find_one({"_id": oid, "user_id": cq.from_user.id})
    if not o or not o.get("lsz_item_id"):
        return await cq.answer("❌ Order not found.", show_alert=True)
    await cq.answer("🔎 Fetching login OTP...")
    status, code, pw_new, info = await lzt.get_login_code(o["lsz_item_id"])
    pw = pw_new or o.get("password") or ""
    twofa_txt = f"🔐 <b>2-Step Password:</b> <code>{esc(pw)}</code>" if pw else "🔓 <b>2-Step Verification:</b> None (Direct Login)"
    if status == "ok":
        is_new_code = o.get("code") != code
        upd = {"code": code}
        if pw and not o.get("password"):
            upd["password"] = pw
        await orders.update_one({"_id": oid}, {"$set": upd})
        if is_new_code:
            await log_otp_received(
                cq.from_user.id,
                o.get("category") or "Fresh Account",
                o.get("country") or o.get("title", "Telegram").replace("Telegram · ", ""),
                o["number"],
            )
        kb_rows = [[B("📋 Copy OTP", copy=code), B("🔄 Refresh OTP", f"lsz:otp:{oid_str}", style="primary")]]
        if pw:
            kb_rows.append([B("🔑 Copy 2FA Pass", copy=pw)])
        kb_rows.append([B("🏠 Main Menu", "back_main", style="primary")])
        return await cq.message.answer(
            f"<pre>✅ Telegram Login OTP</pre>\n{LINE}\n"
            f"📞 <b>Number:</b> <code>{esc(o['number'])}</code>\n"
            f"💬 <b>OTP Code:</b> <code>{esc(code)}</code>\n"
            f"{twofa_txt}",
            parse_mode="HTML",
            reply_markup=KB(*kb_rows),
        )
    if status == "wait":
        return await cq.message.answer(
            f"⏳ <b>Waiting for Login OTP...</b>\n{LINE}\n"
            f"📞 <b>Number:</b> <code>{esc(o['number'])}</code>\n"
            f"{twofa_txt}\n\n"
            "<i>Request the login code inside Telegram first, wait 5 seconds, then tap <b>Get OTP Again</b>.</i>",
            parse_mode="HTML",
            reply_markup=KB([B("🔄 Get OTP Again", f"lsz:otp:{oid_str}", style="success")]),
        )
    await cq.message.answer(f"⚠️ {esc(info)}", parse_mode="HTML")


# ==================== Local Telethon OTP Delivery (Server 1) ====================

@router.callback_query(F.data.startswith("tg:otp:"))
async def get_local_otp(cq: CallbackQuery):
    if is_spamming(cq.from_user.id, "tgotp", 3):
        return await cq.answer("⏳ Checking OTP, wait 3s...", show_alert=True)
    oid_str = cq.data.split(":", 2)[2]
    try:
        oid = ObjectId(oid_str)
    except Exception:
        return await cq.answer("❌ Order not found.", show_alert=True)
    o = await orders.find_one({"_id": oid, "user_id": cq.from_user.id})
    if not o or not o.get("session"):
        return await cq.answer("❌ Account session not found.", show_alert=True)
    aid, ahash = await get_tg_api()
    await cq.answer("🔎 Fetching latest OTP...")
    status, code, info = await tg_session.fetch_latest_otp(o["session"], aid, ahash, after_dt=o.get("date"))
    pw = o.get("password") or ""
    twofa_txt = f"🔐 <b>2-Step Password:</b> <code>{esc(pw)}</code>" if pw else "🔓 <b>2-Step Verification:</b> None (Direct Login)"
    if status == "ok":
        is_new_code = o.get("code") != code
        await orders.update_one({"_id": oid}, {"$set": {"code": code}})
        if is_new_code:
            await log_otp_received(
                cq.from_user.id,
                o.get("category") or "Fresh Account",
                o.get("country") or o.get("title", "Telegram").replace("Telegram · ", ""),
                o["number"],
            )
        kb_rows = [[B("📋 Copy OTP", copy=code), B("🔄 Refresh OTP", f"tg:otp:{oid_str}", style="primary")]]
        if pw:
            kb_rows.append([B("🔑 Copy 2FA Pass", copy=pw)])
        kb_rows.append([B("🏠 Main Menu", "back_main", style="primary")])
        return await cq.message.answer(
            f"<pre>✅ Telegram Login OTP</pre>\n{LINE}\n"
            f"📞 <b>Number:</b> <code>{esc(o['number'])}</code>\n"
            f"💬 <b>OTP Code:</b> <code>{esc(code)}</code>\n"
            f"{twofa_txt}",
            parse_mode="HTML",
            reply_markup=KB(*kb_rows),
        )
    if status == "wait":
        return await cq.message.answer(
            f"⏳ <b>Waiting for new OTP...</b>\n{LINE}\n"
            f"📞 <b>Number:</b> <code>{esc(o['number'])}</code>\n"
            f"{twofa_txt}\n\n"
            "<i>First request login code on Telegram for this number, wait 3–5 seconds, then tap <b>Get OTP</b> again.</i>",
            parse_mode="HTML",
            reply_markup=KB([B("🔄 Get OTP Again", f"tg:otp:{oid_str}", style="success")]),
        )
    await cq.message.answer(esc(info), parse_mode="HTML")


# ==================== QuickCodes S2 Optional Fallback ====================

@router.callback_query(F.data.startswith("qc2:country:"))
async def qc2_country(cq: CallbackQuery):
    if not await gate(cq):
        return
    code = cq.data.split(":", 2)[2]
    rows = await s2_view()
    row = next((r for r in rows or [] if r.get("country_code") == code), None)
    if not row:
        return await cq.answer("❌ Country no longer available", show_alert=True)
    await cq.answer()
    bal = await get_balance(cq.from_user.id)
    price, qty = row["my_price"], int(row.get("stock") or 0)
    text = (
        f"<b>{TITLE} — Purchase</b>\n{LINE}\n"
        f"<blockquote><b>🌍 Country:</b> {esc(row.get('name', code))}\n"
        f"<b>📊 Stock:</b> {qty} accounts\n"
        f"<b>🏷️ Price:</b> {fmt_short(price)}</blockquote>\n{LINE}\n"
        f"💰 <b>Your Balance:</b> {fmt_curr(bal)}\n"
    )
    if bal < price:
        kb = KB([B("💳 Deposit Money (UPI)", "recharge", style="success")], [B("⬅️ Back", "tg:s2:0", style="primary")])
    elif qty < 1:
        kb = KB([B("⬅️ Back", "tg:s2:0", style="primary")])
    else:
        kb = KB([B(f"🛒 Buy for {fmt_short(price)}", f"qc2:confirm:{code}:{price:.2f}", style="success")], [B("⬅️ Back", "tg:s2:0", style="primary")])
    await edit(cq, text, kb)


@router.callback_query(F.data.startswith("qc2:confirm:"))
async def qc2_confirm(cq: CallbackQuery):
    if not await gate(cq):
        return
    if is_spamming(cq.from_user.id, "s2buy", 5):
        return await cq.answer("⏳ Purchase processing... Please wait 5s", show_alert=True)
    _, _, code, shown = cq.data.split(":", 3)
    await cq.answer("🔄 Processing purchase...")
    r = await buy_tg(cq.from_user.id, code, float(shown))
    back = KB([B("⬅️ Back", "tg:s2:0", style="primary")], [B("🏠 Main Menu", "back_main", style="primary")])
    k = r["kind"]
    if k == "ok":
        o = r["order"]
        await log_number_purchased(cq.from_user.id, "Fresh Account", r["country"], o["number"], o["price"])
        text = (
            f"<pre>✅ Purchased Successfully!</pre>\n{LINE}\n"
            f"<b>🌍 Country:</b> {esc(r['country'])}\n"
            f"<b>📞 Number:</b> <code>{esc(o['number'])}</code>\n"
            f"<b>🏷️ Price:</b> {fmt_short(o['price'])}\n"
            f"<b>💸 Balance:</b> {fmt_curr(r['balance'])}\n{LINE}\n"
            "<i>Click 'Get OTP' to receive the login code.</i>"
        )
        return await edit(cq, text, KB([B("📩 Get OTP", f"s2:otp:{o['api_order_id']}", style="success"), B("📋 Copy Number", copy=o["number"])]))
    if k == "funds":
        return await edit(cq, f"❌ <b>Insufficient Balance!</b>\n<i>Shortage: {fmt_curr(r['need'])}</i>", KB([B("💳 Deposit Money (UPI)", "recharge", style="success")], [B("⬅️ Back", "tg:s2:0", style="primary")]))
    await edit(cq, f"❌ <b>Purchase Failed</b>\n{r['text']}", back)


@router.callback_query(F.data.startswith("s2:otp:"))
async def qc2_get_otp(cq: CallbackQuery):
    if is_spamming(cq.from_user.id, "s2otp", 3):
        return await cq.answer("⏳ OTP fetch in progress...", show_alert=True)
    oid = cq.data.split(":", 2)[2]
    r = await tg_code(cq.from_user.id, oid)
    if r["kind"] == "wait":
        return await cq.answer("⏳ No code received yet. Try again in a few seconds...", show_alert=True)
    if r["kind"] == "missing":
        return await cq.answer("❌ Order not found.", show_alert=True)
    if r["kind"] != "ok":
        return await cq.answer("⚠️ Server busy. Please try again in a moment.", show_alert=True)
    await cq.answer()
    code, pw = r["code"], r.get("password") or "None"
    await log_otp_received(cq.from_user.id, "Fresh Account", r.get("country") or "Telegram", r["number"])
    await cq.message.answer(
        f"<pre>Order Completed ✅</pre>\n✅ <b>NUMBER</b> - <code>{esc(r['number'])}</code>\n"
        f"💬 <b>CODE</b> - <code>{esc(code)}</code>\n💬 <b>PASS</b> - <code>{esc(pw)}</code>\n"
        "<i>🚀 Server - 2</i>",
        parse_mode="HTML",
        reply_markup=KB([B("Copy OTP•", copy=code), B("Copy Pass•", copy=pw)]),
    )

@router.callback_query(F.data == "s2:noop")
async def s2_noop(cq: CallbackQuery):
    await cq.answer()
