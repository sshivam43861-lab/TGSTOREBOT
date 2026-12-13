"""Buy Telegram account -> Server 2 API."""
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery
from bson import ObjectId
from db import service_on, get_balance, tg_stock, charge, refund, orders, get_tg_api, utcnow
import tg_session
from flows import s2_view, buy_tg, tg_code
from flags import flag_for, strip_flags
from notify import log_event
from utils import B, KB, esc, fmt_curr, fmt_short, edit, is_spamming, chunk

router = Router()
TITLE = "🚀 Telegram Accounts"
PER_PAGE, PER_ROW = 24, 2
LINE = "━━━━━━━━━━━━━━━━━━━━━"


class TGState(StatesGroup):
    waiting_search = State()


async def _local_stock_rows():
    unsold = await tg_stock.find({"sold": {"$ne": True}}).to_list(500)
    grouped = {}
    for item in unsold:
        country = str(item.get("country") or "Other").strip()
        price = round(float(item.get("price") or 0), 2)
        key = (country.lower(), price)
        if key not in grouped:
            grouped[key] = {
                "country_code": f"LOC_{len(grouped)}",
                "name": country,
                "my_price": price,
                "stock": 0,
                "local": True,
                "country_key": country,
            }
        grouped[key]["stock"] += 1
    return list(grouped.values())


async def _all_tg_rows():
    local = await _local_stock_rows()
    api_rows = await s2_view()
    if api_rows is None and not local:
        return None
    return local + (api_rows or [])


async def build_menu(page=0, query=None):
    rows = await _all_tg_rows()
    if rows is None:
        return (
            "❌ <b>Service is temporarily unavailable.</b>\n<i>Please try again later.</i>",
            KB([B("🏠 Main Menu", "back_main", style="primary")]),
        )
    if not rows:
        return "❌ <b>No countries available right now.</b>", KB([B("🏠 Main Menu", "back_main", style="primary")])
    if query:
        q = query.lower().strip()
        rows = [
            r for r in rows
            if q in str(r.get("country_code") or "").lower()
            or q in str(r.get("name") or "").lower()
            or q in flag_for(strip_flags(r.get("name")))
        ]
        if not rows:
            return (
                f"❌ <b>No countries found for:</b> <code>{esc(query)}</code>",
                KB([B("🔎 Search Country", "s2:search", style="primary")], [B("⬅️ Back to Countries", "s2:page:0", style="primary")]),
            )
    pages = (len(rows) - 1) // PER_PAGE + 1
    page = max(0, min(page, pages - 1))
    btns = []
    for r in rows[page * PER_PAGE:(page + 1) * PER_PAGE]:
        stock = int(r.get("stock") or 0)
        label = f"{'❌ ' if stock <= 0 else ''}{r.get('name', r.get('country_code'))}|{fmt_short(r['my_price'])}"
        btns.append(B(label[:64], f"s2:country:{r['country_code']}"))
    kb_rows = chunk(btns, PER_ROW)
    if pages > 1 and not query:
        nums = [B(f"[{p + 1}]" if p == page else str(p + 1), f"s2:page:{p}") for p in range(pages)]
        kb_rows += chunk(nums, 8)
    kb_rows.append([B("🔎 Search Country", "s2:search", style="primary")])
    kb_rows.append([B("🏠 Main Menu", "back_main", style="primary")])
    head = (f"<b>🔍 Search Results for:</b> <code>{esc(query)}</code>" if query else f"<b>{TITLE}</b>")
    text = (
        f"{head}\n{LINE}\n<b>📄 Page:</b> {page + 1}/{pages}\n{LINE}\n"
        f"<i>Select a country to purchase:</i>"
    )
    return text, KB(*kb_rows)


async def show_menu(target, uid, page=0, query=None):
    text, kb = await build_menu(page, query)
    if not text.startswith("❌"):
        text = f"💰 <b>Your Balance:</b> {fmt_curr(await get_balance(uid))}\n{text}"
    await edit(target, text, kb)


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
    await show_menu(cq, cq.from_user.id, 0)


@router.callback_query(F.data.startswith("s2:page:"))
async def paginate(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not await gate(cq):
        return
    await cq.answer()
    await show_menu(cq, cq.from_user.id, int(cq.data.split(":")[2]))


@router.callback_query(F.data == "s2:search")
async def search_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer("🔍 Enter search query...")
    await edit(
        cq,
        f"<b>🔍 Search Countries</b>\n{LINE}\n"
        "<i>Send country code (e.g. <code>US</code>, <code>IN</code>) or country name/flag.</i>\n"
        "<i>Example: <code>🇮🇳</code> or <code>India</code> or <code>IN</code></i>",
        KB([B("⬅️ Back to Countries", "s2:page:0", style="primary")]),
    )
    await state.set_state(TGState.waiting_search)


@router.message(StateFilter(TGState.waiting_search), F.text, ~F.text.startswith("/"))
async def search_result(msg: Message, state: FSMContext):
    await state.clear()
    q = msg.text.strip()
    wait = await msg.answer("🔍 <i>Searching…</i>", parse_mode="HTML")
    await show_menu(wait, msg.from_user.id, 0, query=q)


@router.callback_query(F.data.startswith("s2:country:"))
async def country(cq: CallbackQuery):
    if not await gate(cq):
        return
    code = cq.data.split(":", 2)[2]
    await cq.answer("🔄 Fetching details...")
    rows = await _all_tg_rows() or []
    row = next((r for r in rows or [] if r.get("country_code") == code), None)
    if not row:
        return await cq.answer("❌ Country no longer available", show_alert=True)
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
        text += f"\n❌ <b>Insufficient Balance!</b>\n<i>Shortage: {fmt_curr(price - bal)}</i>"
        kb = KB([B("💳 Deposit Money (UPI)", "recharge", style="success")], [B("⬅️ Back to Countries", "s2:page:0", style="primary")], [B("🏠 Main Menu", "back_main", style="primary")])
    elif qty < 1:
        text += "\n⚠️ <b>Out of Stock!</b>"
        kb = KB([B("⬅️ Back to Countries", "s2:page:0", style="primary")], [B("🏠 Main Menu", "back_main", style="primary")])
    else:
        text += "\n✅ <b>Ready to purchase?</b>"
        kb = KB(
            [B(f"🛒 Buy for {fmt_short(price)}", f"s2:confirm:{code}:{price:.2f}", style="success")],
            [B("⬅️ Back to Countries", "s2:page:0", style="primary")],
            [B("🏠 Main Menu", "back_main", style="primary")],
        )
    await edit(cq, text, kb)


@router.callback_query(F.data.startswith("s2:confirm:"))
async def confirm(cq: CallbackQuery):
    if not await gate(cq):
        return
    if is_spamming(cq.from_user.id, "s2buy", 5):
        return await cq.answer("⏳ Purchase processing... Please wait 5s", show_alert=True)
    _, _, code, shown = cq.data.split(":", 3)
    await cq.answer("🔄 Processing purchase...")
    await edit(cq, "<b>🔄 Processing Purchase...</b>\n<i>Contacting servers...</i>")
    if code.startswith("LOC_"):
        all_rows = await _all_tg_rows() or []
        row = next((x for x in all_rows if x.get("country_code") == code), None)
        if not row:
            r = {"kind": "fail", "text": "❌ Stock sold out."}
        else:
            price = row["my_price"]
            if not await charge(cq.from_user.id, price):
                r = {"kind": "funds", "need": round(price - await get_balance(cq.from_user.id), 2)}
            else:
                acc = await tg_stock.find_one_and_update(
                    {"country": row["country_key"], "price": price, "sold": {"$ne": True}},
                    {"$set": {"sold": True, "sold_to": cq.from_user.id, "sold_at": utcnow()}},
                )
                if not acc:
                    await refund(cq.from_user.id, price)
                    r = {"kind": "fail", "text": "❌ Stock just sold out. You were not charged."}
                else:
                    pw = acc.get("password") or ""
                    has_sess = bool(acc.get("session"))
                    order = {
                        "user_id": cq.from_user.id,
                        "type": "tg",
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
                    await log_event(
                        f"✈️ <b>Telegram Account Purchased</b>\n"
                        f"• <b>User:</b> <code>{cq.from_user.id}</code>\n"
                        f"• <b>Country:</b> {esc(row['name'])}\n"
                        f"• <b>Price:</b> {fmt_curr(price)}"
                    )
                    bal = await get_balance(cq.from_user.id)
                    twofa_line = (
                        f"\n🔐 <b>2-Step Password:</b> <code>{esc(pw)}</code>"
                        if pw
                        else ("\n🔓 <b>2-Step Verification:</b> None (Direct Login)" if has_sess else (f"\n🔐 <b>Details:</b> <code>{esc(acc.get('details'))}</code>" if acc.get("details") else ""))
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
                    return await edit(
                        cq,
                        f"<pre>✅ Purchased Successfully!</pre>\n{LINE}\n"
                        f"<b>🌍 Country:</b> {esc(row['name'])}\n"
                        f"<b>📞 Number:</b> <code>{esc(acc['number'])}</code>{twofa_line}\n"
                        f"<b>🏷️ Price:</b> {fmt_short(price)}\n"
                        f"<b>💸 Balance:</b> {fmt_curr(bal)}{hint}",
                        KB(*btns),
                    )
    else:
        r = await buy_tg(cq.from_user.id, code, float(shown))
    back = KB([B("◾ Back", "s2:page:0")], [B("◾ Home", "back_main")])
    k = r["kind"]
    if k == "ok":
        o = r["order"]
        await log_event(
            f"✈️ <b>Telegram Account Purchased</b>\n"
            f"• <b>User:</b> <code>{cq.from_user.id}</code>\n"
            f"• <b>Country:</b> {esc(r['country'])}\n"
            f"• <b>Price:</b> {fmt_curr(o['price'])}"
        )
        text = (
            f"<pre>✅ Purchased Successfully!</pre>\n{LINE}\n"
            f"<b>🌍 Country:</b> {esc(r['country'])}\n"
            f"<b>📞 Number:</b> <code>{esc(o['number'])}</code>\n"
            f"<b>🏷️ Price:</b> {fmt_short(o['price'])}\n"
            f"<b>💸 Balance:</b> {fmt_curr(r['balance'])}\n{LINE}\n"
            f"<i>Click 'Get OTP' to receive the login code.</i>"
        )
        return await edit(
            cq,
            text,
            KB([B("📩 Get OTP", f"s2:otp:{o['api_order_id']}", style="success"), B("📋 Copy Number", copy=o["number"])]),
        )
    if k == "price":
        await cq.message.answer(f"ℹ️ Price changed to <b>{fmt_short(r['price'])}</b>. Please confirm again.", parse_mode="HTML")
        return await show_menu(cq, cq.from_user.id, 0)
    if k == "funds":
        return await edit(
            cq,
            f"❌ <b>Insufficient Balance!</b>\n<i>Shortage: {fmt_curr(r['need'])}</i>",
            KB([B("💳 Deposit Money (UPI)", "recharge", style="success")], [B("⬅️ Back to Countries", "s2:page:0", style="primary")]),
        )
    await edit(cq, f"❌ <b>Purchase Failed</b>\n{r['text']}", back)


@router.callback_query(F.data.startswith("s2:otp:"))
async def get_otp(cq: CallbackQuery):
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
    await cq.message.answer(
        f"<pre>Order Completed ✅</pre>\n✅ <b>NUMBER</b> - <code>{esc(r['number'])}</code>\n"
        f"💬 <b>CODE</b> - <code>{esc(code)}</code>\n💬 <b>PASS</b> - <code>{esc(pw)}</code>\n"
        f"<i>🚀 Server - 2</i>",
        parse_mode="HTML",
        reply_markup=KB([B("Copy OTP•", copy=code), B("Copy Pass•", copy=pw)]),
    )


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
        await orders.update_one({"_id": oid}, {"$set": {"code": code}})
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
