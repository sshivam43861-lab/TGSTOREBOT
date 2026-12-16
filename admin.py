"""/admin panel: services ON/OFF, profit %, API keys, live balances, payment settings, manual credit/debit."""
import re
from aiogram import Router, F
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery
import asyncio
from config import ADMIN_IDS, BOT_TITLE
from db import get_settings, set_setting, users, tg_stock, orders, smm_orders, get_log_channels, get_force_channels, get_admins, is_admin, get_panels, get_tg_api, get_lsz_config, get_lsz_extra_inr, utcnow
import panels
import tg_session
import lzt
from notify import get_bot
from flows import admin_credit, admin_debit, with_profit
from db import get_country_price, get_all_country_prices, set_country_price, reset_all_country_prices
from qc import qc, get_api_base
from utils import B, KB, esc, fmt_curr, edit, SEP

router = Router()
async def IS_ADMIN(event):
    u = getattr(event, 'from_user', None)
    return bool(u and await is_admin(u.id))

SERVICES = [("tg", "Telegram Accounts"), ("wa", "WhatsApp Accounts"), ("otp", "All Apps OTP"), ("smm", "SMM Panel")]
APIS = [("s2", "Server 2", "Telegram accounts"), ("s3", "Server 3", "OTP + WhatsApp"), ("smm", "SMM Panel", "social media")]
PAY_FIELDS = {
    "AUTO_UPI_ID": ("Auto UPI ID", "Send the UPI ID that receives Auto UPI payments (e.g. name@bank)."),
    "UTR_API_URL": ("UTR API URL", "Send the UTR verification API URL (https://…)."),
    "UTR_API_MAIL": ("UTR API Mail", "Send the e-mail used by the UTR verification API."),
    "UTR_API_PASS": ("UTR App Password", "Send the app password for that e-mail."),
    "MANUAL_UPI_ID": ("Manual UPI ID", "Send the UPI ID for manual payments (e.g. name@bank)."),
    "MANUAL_QR_FILE_ID": ("Manual QR", "Send the QR code as a PHOTO."),
}
SECRET = {"UTR_API_PASS"}


class Adm(StatesGroup):
    key = State()
    api_base = State()
    profit = State()
    value = State()
    credit = State()
    debit = State()
    broadcast = State()
    add_log = State()
    add_fjoin = State()
    add_admin = State()
    add_stock = State()
    panel_name = State()
    panel_url = State()
    panel_key = State()
    panel_profit = State()
    st_country = State()
    st_price = State()
    st_phone = State()
    st_otp = State()
    st_2fa = State()
    tg_api_id = State()
    tg_api_hash = State()
    lsz_token = State()
    lsz_url = State()
    lsz_rate = State()
    cty_price = State()
    cty_search = State()
    lsz_extra = State()
    user_search = State()
    user_bal_edit = State()


def mask(v, keep=6):
    v = v or ""
    return "❌ not set" if not v else (v[:keep] + "…" + v[-4:] if len(v) > keep + 6 else "••••")


async def _del(msg):
    try:
        await msg.delete()
    except Exception:
        pass


# ============================== home ==============================
async def home(target):
    text = f"⚙️ <b>ADMIN PANEL</b>\n{SEP}\n<i>{esc(BOT_TITLE)}</i>"
    kb = KB(
        [B("🛎 Services ON/OFF", "adm:svc"), B("📈 Profit %", "adm:profit")],
        [B("🔑 API Keys", "adm:api"), B("💰 Live Balances", "adm:bal")],
        [B("💳 Payments", "adm:pay"), B("📢 Broadcast", "adm:bc")],
        [B("🔐 Force Join", "adm:fjoin"), B("🪵 Logger Channels", "adm:logs")],
        [B("👑 Manage Admins", "adm:admins"), B("🖥 Panels & Servers", "adm:panels")],
        [B("📥 Server 1 · TG Stock", "adm:stock"), B("💬 Server 3 · WA Stock", "adm:wastock")],
        [B("🌐 Server 2 · Marketplace", "adm:lsz"), B("🌍 Country Prices", "adm:cty:0")],
        [B("👥 User Balances", "adm:users:0", style="success")],
        [B("⬅️ Main Menu", "back_main", style="primary")],
    )
    await edit(target, text, kb)


@router.message(Command("admin"), IS_ADMIN)
async def admin_cmd(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer(
        f"⚙️ <b>ADMIN PANEL</b>\n{SEP}\n<i>{esc(BOT_TITLE)}</i>",
        parse_mode="HTML",
        reply_markup=KB(
            [B("🛎 Services ON/OFF", "adm:svc"), B("📈 Profit %", "adm:profit")],
            [B("🔑 API Keys", "adm:api"), B("💰 Live Balances", "adm:bal")],
            [B("💳 Payments", "adm:pay"), B("📢 Broadcast", "adm:bc")],
        [B("🔐 Force Join", "adm:fjoin"), B("🪵 Logger Channels", "adm:logs")],
        [B("👑 Manage Admins", "adm:admins"), B("🖥 Panels & Servers", "adm:panels")],
        [B("📥 Server 1 · TG Stock", "adm:stock"), B("💬 Server 3 · WA Stock", "adm:wastock")],
        [B("🌐 Server 2 · Marketplace", "adm:lsz"), B("🌍 Country Prices", "adm:cty:0")],
        [B("👥 User Balances", "adm:users:0", style="success")],
        [B("⬅️ Main Menu", "back_main", style="primary")],
        ),
    )


@router.callback_query(F.data == "adm:home", IS_ADMIN)
async def home_cb(cq: CallbackQuery, state: FSMContext):
    await tg_session.cancel_login(cq.from_user.id)
    await state.clear()
    await cq.answer()
    await home(cq)


# ============================== services ==============================
async def render_services(cq):
    s = await get_settings()
    rows = [[B(f"{'✅' if s['services'].get(k, True) else '❌'} {n}", f"adm:tog:{k}")] for k, n in SERVICES]
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(cq, f"🛎 <b>Services</b>\n{SEP}\n<i>Tap to switch a service ON / OFF for your users.</i>", KB(*rows))


@router.callback_query(F.data == "adm:svc", IS_ADMIN)
async def svc(cq: CallbackQuery):
    await cq.answer()
    await render_services(cq)


@router.callback_query(F.data.startswith("adm:tog:"), IS_ADMIN)
async def svc_toggle(cq: CallbackQuery):
    key = cq.data.split(":")[2]
    if key not in dict(SERVICES):
        return await cq.answer()
    s = await get_settings()
    new = not s["services"].get(key, True)
    await set_setting(**{f"services.{key}": new})
    await cq.answer(f"{dict(SERVICES)[key]}: {'ON' if new else 'OFF'}")
    await render_services(cq)


# ============================== profit % ==============================
async def render_profit(cq):
    s = await get_settings()
    extra = await get_lsz_extra_inr()
    lines = [f"• <b>{n}</b> ({d}): <b>{float(s['profit'].get(k, 0)):g}%</b>" for k, n, d in APIS]
    lines.append(f"• <b>Server 2 Flat Markup:</b> <b>+₹{extra:g}</b> (on panel rate)")
    rows = [[B(f"✏️ {n} profit %", f"adm:pset:{k}")] for k, n, d in APIS]
    rows.append([B(f"➕ Server 2 Flat Markup (+₹{extra:g})", "adm:lsz_extra", style="primary")])
    rows.append([B("🌍 Per-Country Pricing (Server 2)", "adm:cty:0", style="success")])
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(
        cq,
        f"📈 <b>Profit & Pricing</b>\n{SEP}\n" + "\n".join(lines) +
        "\n\n<i>Server 2 price = Panel price + % + Flat Markup (or your custom country price).</i>",
        KB(*rows),
    )


@router.callback_query(F.data == "adm:profit", IS_ADMIN)
async def profit(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_profit(cq)


@router.callback_query(F.data.startswith("adm:pset:"), IS_ADMIN)
async def profit_prompt(cq: CallbackQuery, state: FSMContext):
    k = cq.data.split(":")[2]
    if k not in {a[0] for a in APIS}:
        return await cq.answer()
    await cq.answer()
    await state.set_state(Adm.profit)
    await state.update_data(srv=k)
    n = next(a[1] for a in APIS if a[0] == k)
    await edit(
        cq,
        f"✏️ <b>{n} profit %</b>\nSend a number from 0 to 1000 (example: <code>15</code> or <code>12.5</code>).",
        KB([B("⬅️ Back", "adm:profit")]),
    )


@router.message(StateFilter(Adm.profit), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def profit_save(msg: Message, state: FSMContext):
    try:
        v = float(msg.text.strip().replace("%", ""))
        assert 0 <= v <= 1000
    except Exception:
        return await msg.answer("❌ Send a number between 0 and 1000.")
    k = (await state.get_data()).get("srv")
    await state.clear()
    await set_setting(**{f"profit.{k}": round(v, 2)})
    await msg.answer(
        f"✅ Profit for <b>{next(a[1] for a in APIS if a[0] == k)}</b> set to <b>{v:g}%</b>.",
        parse_mode="HTML",
        reply_markup=KB([B("📈 Profit %", "adm:profit")]),
    )


# ============================== API keys ==============================
async def render_api(cq):
    s = await get_settings()
    base = await get_api_base()
    lines = [f"• <b>API Base URL:</b> <code>{esc(base or '❌ not set')}</code>"]
    lines.extend(f"• <b>{n}</b> ({d})\n   <code>{esc(mask(s['api_keys'].get(k)))}</code>" for k, n, d in APIS)
    rows = [[B("🌐 LSZ Market (Server 2)", "adm:lsz", style="success")], [B("🌐 Set QC API Base URL", "adm:apibase")]]
    rows.extend([B(f"✏️ Change {n} key", f"adm:kset:{k}")] for k, n, d in APIS)
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(
        cq,
        f"🔑 <b>Reseller API Keys</b>\n{SEP}\n" + "\n".join(lines),
        KB(*rows),
    )


@router.callback_query(F.data == "adm:api", IS_ADMIN)
async def api(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_api(cq)


@router.callback_query(F.data == "adm:apibase", IS_ADMIN)
async def apibase_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.api_base)
    await edit(
        cq,
        "🌐 <b>Send API Base URL</b>\nExample: <code>https://api.example.com</code>",
        KB([B("⬅️ Back", "adm:api")]),
    )


@router.message(StateFilter(Adm.api_base), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def apibase_save(msg: Message, state: FSMContext):
    url = msg.text.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        return await msg.answer("❌ URL must start with http:// or https://")
    await state.clear()
    await set_setting(QC_API_BASE=url)
    await msg.answer(
        f"✅ <b>API Base URL saved:</b>\n<code>{esc(url)}</code>",
        parse_mode="HTML",
        reply_markup=KB([B("🔑 API Keys", "adm:api")]),
    )


@router.callback_query(F.data.startswith("adm:kset:"), IS_ADMIN)
async def key_prompt(cq: CallbackQuery, state: FSMContext):
    k = cq.data.split(":")[2]
    if k not in {a[0] for a in APIS}:
        return await cq.answer()
    await cq.answer()
    await state.set_state(Adm.key)
    await state.update_data(srv=k)
    n = next(a[1] for a in APIS if a[0] == k)
    await edit(
        cq,
        f"✏️ <b>Send your {n} API key</b>\nIt starts with <code>qc_{k}_</code>.\n"
        "<i>Your message will be deleted right after for safety.</i>",
        KB([B("⬅️ Back", "adm:api")]),
    )


@router.message(StateFilter(Adm.key), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def key_save(msg: Message, state: FSMContext):
    k = (await state.get_data()).get("srv")
    key = msg.text.strip()
    await _del(msg)
    name = next(a[1] for a in APIS if a[0] == k)
    if not key.startswith(f"qc_{k}_"):
        return await msg.answer(f"❌ That is not a {name} key. It must start with <code>qc_{k}_</code>. Send it again.", parse_mode="HTML")
    st, d = await qc(k, "GET", "/v1/balance", key=key)
    if st in (401, 403):
        return await msg.answer(f"❌ <b>Key rejected:</b> {esc(d.get('message'))}\nSend a valid key.", parse_mode="HTML")
    await state.clear()
    await set_setting(**{f"api_keys.{k}": key})
    note = (
        f"💰 API wallet: <b>{fmt_curr(d.get('balance'))}</b>"
        if d.get("ok")
        else f"⚠️ Saved, but the API could not be checked right now ({esc(d.get('message'))})."
    )
    await msg.answer(f"✅ <b>{name} key saved.</b>\n{note}", parse_mode="HTML", reply_markup=KB([B("🔑 API Keys", "adm:api")]))


# ============================== live balances ==============================
@router.callback_query(F.data == "adm:bal", IS_ADMIN)
async def balances(cq: CallbackQuery):
    await cq.answer("Checking…")
    lines = []
    _url, lsz_tok, _rate = await get_lsz_config()
    if lsz_tok:
        ok, lbal, lcur, lerr = await lzt.get_balance()
        if ok:
            lines.append(f"✅ <b>LSZ Market (Server 2)</b> — Wallet: <b>{lbal:g} {esc(lcur)}</b>")
        else:
            lines.append(f"❌ <b>LSZ Market (Server 2)</b> — {esc(lerr)}")
    else:
        lines.append("➖ <b>LSZ Market (Server 2)</b> — token not set")
    for k, n, d in APIS:
        st, r = await qc(k, "GET", "/v1/balance")
        if r.get("ok"):
            lines.append(f"✅ <b>{n}</b> — API wallet: <b>{fmt_curr(r.get('balance'))}</b>")
        elif r.get("error") == "no_key":
            lines.append(f"➖ <b>{n}</b> — key not set")
        else:
            lines.append(f"❌ <b>{n}</b> — {esc(r.get('message') or r.get('error'))}")
    await edit(
        cq,
        f"💰 <b>Live API Balances</b>\n{SEP}\n" + "\n".join(lines) +
        "\n\n<i>This is your reseller API wallet balance.</i>",
        KB([B("👥 Check User Balances", "adm:users:0", style="success")], [B("🔄 Refresh", "adm:bal")], [B("⬅️ Back", "adm:home", style="primary")]),
    )


# ============================== payments ==============================
async def render_pay(cq):
    s = await get_settings()
    qr = "✅ set" if s["MANUAL_QR_FILE_ID"] else "❌ not set"
    text = (
        f"💳 <b>Payments</b>\n{SEP}\n"
        f"<b>Auto UPI:</b> {'🟢 ON' if s['auto_upi_active'] else '🔴 OFF'}\n"
        f"• UPI ID: <code>{esc(s['AUTO_UPI_ID'] or '-')}</code>\n"
        f"• API URL: <code>{esc(s['UTR_API_URL'] or '-')}</code>\n"
        f"• Mail: <code>{esc(s['UTR_API_MAIL'] or '-')}</code>\n"
        f"• App password: {'✅ set' if s['UTR_API_PASS'] else '❌ not set'}\n\n"
        f"<b>Manual UPI:</b> {'🟢 ON' if s['manual_upi_active'] else '🔴 OFF'}\n"
        f"• UPI ID: <code>{esc(s['MANUAL_UPI_ID'] or '-')}</code>\n• QR: {qr}"
    )
    kb = KB(
        [B(f"Auto UPI: {'ON' if s['auto_upi_active'] else 'OFF'}", "adm:ptog:auto_upi_active"),
         B(f"Manual UPI: {'ON' if s['manual_upi_active'] else 'OFF'}", "adm:ptog:manual_upi_active")],
        [B("Auto UPI ID", "adm:fset:AUTO_UPI_ID"), B("UTR API URL", "adm:fset:UTR_API_URL")],
        [B("UTR Mail", "adm:fset:UTR_API_MAIL"), B("UTR App Pass", "adm:fset:UTR_API_PASS")],
        [B("Manual UPI ID", "adm:fset:MANUAL_UPI_ID"), B("Manual QR", "adm:fset:MANUAL_QR_FILE_ID")],
        [B("⬅️ Back", "adm:home", style="primary")],
    )
    await edit(cq, text, kb)


@router.callback_query(F.data == "adm:pay", IS_ADMIN)
async def pay(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_pay(cq)


@router.callback_query(F.data.startswith("adm:ptog:"), IS_ADMIN)
async def pay_toggle(cq: CallbackQuery):
    k = cq.data.split(":")[2]
    if k not in ("auto_upi_active", "manual_upi_active"):
        return await cq.answer()
    s = await get_settings()
    await set_setting(**{k: not s[k]})
    await cq.answer("Updated")
    await render_pay(cq)


@router.callback_query(F.data.startswith("adm:fset:"), IS_ADMIN)
async def field_prompt(cq: CallbackQuery, state: FSMContext):
    f = cq.data.split(":")[2]
    if f not in PAY_FIELDS:
        return await cq.answer()
    await cq.answer()
    await state.set_state(Adm.value)
    await state.update_data(field=f)
    await edit(cq, f"✏️ <b>{PAY_FIELDS[f][0]}</b>\n{PAY_FIELDS[f][1]}", KB([B("⬅️ Back", "adm:pay")]))


@router.message(StateFilter(Adm.value), IS_ADMIN, F.photo)
async def field_photo(msg: Message, state: FSMContext):
    f = (await state.get_data()).get("field")
    if f != "MANUAL_QR_FILE_ID":
        return await msg.answer("❌ Send text for this field.")
    await state.clear()
    await set_setting(MANUAL_QR_FILE_ID=msg.photo[-1].file_id)
    await msg.answer("✅ Manual QR saved.", reply_markup=KB([B("💳 Payments", "adm:pay")]))


@router.message(StateFilter(Adm.value), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def field_text(msg: Message, state: FSMContext):
    f = (await state.get_data()).get("field")
    v = msg.text.strip()
    if f in SECRET:
        await _del(msg)
    if f == "MANUAL_QR_FILE_ID":
        return await msg.answer("📸 Please send the QR as a photo.")
    if f in ("AUTO_UPI_ID", "MANUAL_UPI_ID", "UTR_API_MAIL") and "@" not in v:
        return await msg.answer("❌ That does not look right (missing @). Send it again.")
    if f == "UTR_API_URL" and not v.startswith(("http://", "https://")):
        return await msg.answer("❌ The URL must start with http:// or https://")
    await state.clear()
    await set_setting(**{f: v})
    await msg.answer(f"✅ <b>{PAY_FIELDS[f][0]}</b> saved.", parse_mode="HTML", reply_markup=KB([B("💳 Payments", "adm:pay")]))


# ============================== manual credit / debit ==============================
def _parse(text):
    m = re.match(r"^\s*(\d{1,15})[\s,]+(\d+(?:\.\d+)?)\s*$", text or "")
    return (int(m.group(1)), float(m.group(2))) if m else None


async def _apply(msg, text, credit):
    p = _parse(text)
    if not p or p[1] <= 0:
        return await msg.answer("❌ Format: <code>user_id amount</code>  (example: <code>123456789 50</code>)", parse_mode="HTML")
    uid, amt = p
    u = await users.find_one({"_id": uid})
    if not u:
        return await msg.answer("❌ User not found (they must have started the bot).")
    await (admin_credit if credit else admin_debit)(uid, amt)
    nb = (await users.find_one({"_id": uid}) or {}).get("balance", 0)
    await msg.answer(
        f"✅ {'Credited' if credit else 'Debited'} {fmt_curr(amt)} {'to' if credit else 'from'} <code>{uid}</code>\n"
        f"New balance: <b>{fmt_curr(nb)}</b>",
        parse_mode="HTML",
    )


@router.message(Command("credit"), IS_ADMIN)
async def credit_cmd(msg: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    if command.args:
        return await _apply(msg, command.args, True)
    await state.set_state(Adm.credit)
    await msg.answer("➕ <b>Add balance</b>\nSend: <code>user_id amount</code>", parse_mode="HTML")


@router.message(Command("debit"), IS_ADMIN)
async def debit_cmd(msg: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    if command.args:
        return await _apply(msg, command.args, False)
    await state.set_state(Adm.debit)
    await msg.answer("➖ <b>Deduct balance</b>\nSend: <code>user_id amount</code>", parse_mode="HTML")


@router.message(StateFilter(Adm.credit), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def credit_state(msg: Message, state: FSMContext):
    await state.clear()
    await _apply(msg, msg.text, True)


@router.message(StateFilter(Adm.debit), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def debit_state(msg: Message, state: FSMContext):
    await state.clear()
    await _apply(msg, msg.text, False)


# ============================== broadcast ==============================
@router.callback_query(F.data == "adm:bc", IS_ADMIN)
async def bc_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.broadcast)
    await edit(
        cq,
        f"📢 <b>Broadcast to All Users</b>\n{SEP}\n"
        "Send the announcement message you want to deliver to every bot user (e.g. stock update or price drop).",
        KB([B("❌ Cancel", "adm:home", style="danger")]),
    )


@router.message(StateFilter(Adm.broadcast), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def bc_send(msg: Message, state: FSMContext):
    await state.clear()
    status_msg = await msg.answer("📢 <i>Sending broadcast...</i>", parse_mode="HTML")
    bot = get_bot() or msg.bot
    sent, failed = 0, 0
    cursor = users.find({}, {"_id": 1})
    async for u in cursor:
        try:
            await bot.send_message(u["_id"], esc(msg.text), parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await edit(
        status_msg,
        f"✅ <b>Broadcast Completed</b>\n• <b>Sent:</b> {sent}\n• <b>Failed:</b> {failed}",
        KB([B("⬅️ Admin Panel", "adm:home", style="primary")]),
    )


# ============================== logger channels ==============================
async def render_logs(target):
    cids = await get_log_channels()
    lines = [f"• <code>{esc(c)}</code>" for c in cids] if cids else ["<i>No logger channels set.</i>"]
    rows = [[B(f"🗑 Remove {c}", f"adm:lgdel:{i}", style="danger")] for i, c in enumerate(cids)]
    rows.append([B("➕ Add Logger Channel", "adm:lgadd", style="success")])
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(
        target,
        f"🪵 <b>Logger Channels</b>\n{SEP}\n" + "\n".join(lines) +
        "\n\n<i>Make sure the bot is Admin in each logger channel.</i>",
        KB(*rows),
    )


@router.callback_query(F.data == "adm:logs", IS_ADMIN)
async def logs_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_logs(cq)


@router.callback_query(F.data.startswith("adm:lgdel:"), IS_ADMIN)
async def logs_del(cq: CallbackQuery):
    idx = int(cq.data.split(":")[2])
    cids = await get_log_channels()
    if 0 <= idx < len(cids):
        removed = cids.pop(idx)
        await set_setting(log_channels=cids)
        await cq.answer(f"Removed {removed}")
    else:
        await cq.answer()
    await render_logs(cq)


@router.callback_query(F.data == "adm:lgadd", IS_ADMIN)
async def logs_add_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.add_log)
    await edit(
        cq,
        f"➕ <b>Add Logger Channel</b>\n{SEP}\n"
        "Send any of these:\n"
        "• Channel ID (example: <code>-1001234567890</code>)\n"
        "• Public channel username or link (example: <code>@mylogs</code> or <code>https://t.me/mylogs</code>)\n"
        "• Or <b>forward</b> a message from that channel.",
        KB([B("❌ Cancel", "adm:logs", style="danger")]),
    )


@router.message(StateFilter(Adm.add_log), IS_ADMIN)
async def logs_add_save(msg: Message, state: FSMContext):
    if msg.text and msg.text.startswith("/"):
        return
    cid = None
    if getattr(msg, "forward_from_chat", None):
        cid = msg.forward_from_chat.id
    elif msg.text:
        raw = msg.text.strip()
        if "t.me/" in raw:
            raw = "@" + raw.split("t.me/", 1)[1].strip("/").split("?")[0]
        if raw.lstrip("-").isdigit():
            cid = int(raw)
        elif raw.startswith("@"):
            try:
                chat = await (get_bot() or msg.bot).get_chat(raw)
                cid = chat.id
            except Exception as e:
                return await msg.answer(f"❌ Could not find channel <code>{esc(raw)}</code>: {esc(e)}", parse_mode="HTML")
    if cid is None:
        return await msg.answer("❌ Send a valid channel ID (e.g. <code>-100...</code>), <code>@username</code>, or forward a channel message.", parse_mode="HTML")
    cids = await get_log_channels()
    if cid not in cids:
        cids.append(cid)
        await set_setting(log_channels=cids)
    await state.clear()
    await msg.answer(
        f"✅ Logger channel <code>{cid}</code> added.",
        parse_mode="HTML",
        reply_markup=KB([B("🪵 Logger Channels", "adm:logs", style="primary")]),
    )


# ============================== force join channels ==============================
async def render_fjoin(target):
    fcs = await get_force_channels()
    lines = []
    rows = []
    for i, ch in enumerate(fcs):
        title = ch.get("title") or ch.get("url") or ch.get("chat_id")
        cid = ch.get("chat_id")
        url = ch.get("url") or "-"
        lines.append(f"• <b>{esc(title)}</b> (<code>{esc(cid)}</code>)\n  {esc(url)}")
        rows.append([B(f"🗑 Remove {str(title)[:20]}", f"adm:fjdel:{i}", style="danger")])
    if not lines:
        lines = ["<i>No force join channels set.</i>"]
    rows.append([B("➕ Add Force Channel", "adm:fjadd", style="success")])
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(
        target,
        f"🔐 <b>Force Join Channels</b>\n{SEP}\n" + "\n".join(lines) +
        "\n\n<i>Make sure the bot is Admin in each force join channel.</i>",
        KB(*rows),
    )


@router.callback_query(F.data == "adm:fjoin", IS_ADMIN)
async def fjoin_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_fjoin(cq)


@router.callback_query(F.data.startswith("adm:fjdel:"), IS_ADMIN)
async def fjoin_del(cq: CallbackQuery):
    idx = int(cq.data.split(":")[2])
    fcs = await get_force_channels()
    if 0 <= idx < len(fcs):
        removed = fcs.pop(idx)
        await set_setting(force_channels=fcs)
        await cq.answer(f"Removed {removed.get('title') or removed.get('chat_id')}")
    else:
        await cq.answer()
    await render_fjoin(cq)


@router.callback_query(F.data == "adm:fjadd", IS_ADMIN)
async def fjoin_add_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.add_fjoin)
    await edit(
        cq,
        f"➕ <b>Add Force Join Channel</b>\n{SEP}\n"
        "Send any of these:\n"
        "• Public link or username: <code>https://t.me/RADHEBHAI_OP</code> or <code>@RADHEBHAI_OP</code>\n"
        "• Private channel ID + invite link: <code>-1001234567890 https://t.me/+xxxx</code>\n"
        "• Channel ID alone (bot must be admin with invite permission): <code>-1001234567890</code>",
        KB([B("❌ Cancel", "adm:fjoin", style="danger")]),
    )


@router.message(StateFilter(Adm.add_fjoin), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def fjoin_add_save(msg: Message, state: FSMContext):
    parts = msg.text.strip().split()
    cid, url, title = None, "", ""
    bot = get_bot() or msg.bot

    if len(parts) >= 2 and parts[0].lstrip("-").isdigit():
        cid = int(parts[0])
        url = parts[1].strip()
    else:
        raw = parts[0].strip()
        if raw.lstrip("-").isdigit():
            cid = int(raw)
        elif "t.me/" in raw:
            url = raw if raw.startswith("http") else "https://" + raw
            if "+" not in raw and "/joinchat/" not in raw:
                handle = "@" + raw.split("t.me/", 1)[1].strip("/").split("?")[0]
                cid = handle
                title = handle.lstrip("@")
        elif raw.startswith("@"):
            cid = raw
            url = "https://t.me/" + raw[1:]
            title = raw[1:]

    if cid is None:
        return await msg.answer(
            "❌ Send <code>https://t.me/username</code>, <code>@username</code>, or <code>-100... https://t.me/...</code>.",
            parse_mode="HTML",
        )

    try:
        chat = await bot.get_chat(cid)
        cid = chat.id
        title = chat.title or chat.username or title or str(cid)
        if not url:
            if chat.username:
                url = f"https://t.me/{chat.username}"
            elif getattr(chat, "invite_link", None):
                url = chat.invite_link
    except Exception:
        if not title:
            title = url.split("t.me/", 1)[1].strip("/") if "t.me/" in url else str(cid)

    if not url:
        return await msg.answer(
            "❌ Could not auto-detect invite link. Send: <code>-100... https://t.me/...</code>",
            parse_mode="HTML",
        )

    fcs = await get_force_channels()
    fcs = [c for c in fcs if str(c.get("chat_id")) != str(cid) and (not url or c.get("url") != url)]
    fcs.append({"chat_id": cid, "url": url, "title": title})
    await set_setting(force_channels=fcs)
    await state.clear()
    await msg.answer(
        f"✅ Force Join channel added: <b>{esc(title)}</b> (<code>{esc(cid)}</code>)",
        parse_mode="HTML",
        reply_markup=KB([B("🔐 Force Join", "adm:fjoin", style="primary")]),
    )


# ============================== manage admins ==============================
async def render_admins(target):
    adms = await get_admins()
    lines = []
    rows = []
    for aid in adms:
        is_owner = aid in ADMIN_IDS
        tag = " (Owner)" if is_owner else ""
        lines.append(f"• <code>{aid}</code>{tag}")
        if not is_owner:
            rows.append([B(f"🗑 Remove {aid}", f"adm:admdel:{aid}", style="danger")])
    rows.append([B("➕ Add Admin", "adm:admadd", style="success")])
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(
        target,
        f"👑 <b>Manage Admins</b>\n{SEP}\n" + "\n".join(lines) +
        "\n\n<i>Admins can use /admin, approve payments, add stock, channels &amp; panels.</i>",
        KB(*rows),
    )


@router.callback_query(F.data == "adm:admins", IS_ADMIN)
async def admins_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_admins(cq)


@router.callback_query(F.data.startswith("adm:admdel:"), IS_ADMIN)
async def admin_del(cq: CallbackQuery):
    target_id = int(cq.data.split(":")[2])
    if target_id in ADMIN_IDS:
        return await cq.answer("Owner cannot be removed.", show_alert=True)
    s = await get_settings()
    adms = [int(x) for x in (s.get("admins") or []) if int(x) != target_id]
    await set_setting(admins=adms)
    await cq.answer(f"Removed {target_id}")
    await render_admins(cq)


@router.callback_query(F.data == "adm:admadd", IS_ADMIN)
async def admin_add_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.add_admin)
    await edit(
        cq,
        f"➕ <b>Add New Admin</b>\n{SEP}\n"
        "Send the user's numeric <b>Telegram User ID</b> (example: <code>123456789</code>)\n"
        "Or <b>forward</b> any message from that user.",
        KB([B("❌ Cancel", "adm:admins", style="danger")]),
    )


@router.message(StateFilter(Adm.add_admin), IS_ADMIN)
async def admin_add_save(msg: Message, state: FSMContext):
    if msg.text and msg.text.startswith("/"):
        return
    uid = None
    if getattr(msg, "forward_from", None):
        uid = msg.forward_from.id
    elif msg.text and msg.text.strip().isdigit():
        uid = int(msg.text.strip())
    if not uid:
        return await msg.answer("❌ Send a valid numeric User ID (e.g. <code>123456789</code>).", parse_mode="HTML")
    adms = await get_admins()
    if uid not in adms:
        adms.append(uid)
        await set_setting(admins=adms)
    await state.clear()
    await msg.answer(
        f"✅ User <code>{uid}</code> is now an <b>Admin</b>.",
        parse_mode="HTML",
        reply_markup=KB([B("👑 Manage Admins", "adm:admins", style="primary")]),
    )


# ============================== TG stock (manual IDs) ==============================
async def render_stock(target):
    unsold = await tg_stock.find({"sold": {"$ne": True}}).to_list(500)
    counts = {}
    for item in unsold:
        c = f"{item.get('country', 'Other')} (₹{float(item.get('price') or 0):g})"
        counts[c] = counts.get(c, 0) + 1
    lines = [f"• <b>{esc(k)}:</b> {v} left" for k, v in counts.items()] if counts else ["<i>No manual TG stock uploaded yet.</i>"]
    await edit(
        target,
        f"📥 <b>Server 1 — Direct TG Account Stock ({len(unsold)} total)</b>\n{SEP}\n" + "\n".join(lines),
        KB(
            [B("📲 Add Real Account (OTP Login)", "adm:stlogin", style="success")],
            [B("📝 Bulk Add (Text Format)", "adm:stadd", style="primary")],
            [B("🔑 Set TG API_ID / API_HASH", "adm:tgapi", style="primary")],
            [B("🗑 Clear All Unsold Stock", "adm:stclr", style="danger")] if unsold else [],
            [B("⬅️ Back", "adm:home", style="primary")],
        ),
    )


@router.callback_query(F.data == "adm:stock", IS_ADMIN)
async def stock_menu(cq: CallbackQuery, state: FSMContext):
    await tg_session.cancel_login(cq.from_user.id)
    await state.clear()
    await cq.answer()
    await render_stock(cq)


@router.callback_query(F.data == "adm:stclr", IS_ADMIN)
async def stock_clear(cq: CallbackQuery):
    await tg_stock.delete_many({"sold": {"$ne": True}})
    await cq.answer("Unsold stock cleared.")
    await render_stock(cq)


@router.callback_query(F.data == "adm:stadd", IS_ADMIN)
async def stock_add_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.add_stock)
    await edit(
        cq,
        f"➕ <b>Add Telegram Account IDs</b>\n{SEP}\n"
        "Send one account per line in this format:\n"
        "<code>Country | Price | Number | Details/2FA</code>\n\n"
        "<b>Example:</b>\n"
        "<code>India 🇮🇳 | 45 | +919876543210 | 2FA: 1234</code>\n"
        "<code>USA 🇺🇸 | 35 | +15551234567 | Session/Pass</code>",
        KB([B("❌ Cancel", "adm:stock", style="danger")]),
    )


@router.message(StateFilter(Adm.add_stock), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def stock_add_save(msg: Message, state: FSMContext):
    added = 0
    for line in msg.text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            continue
        country = parts[0] or "Other"
        try:
            price = round(float(parts[1].replace("₹", "").strip()), 2)
        except Exception:
            continue
        number = parts[2]
        details = parts[3] if len(parts) > 3 else ""
        if not number or price <= 0:
            continue
        await tg_stock.insert_one({
            "country": country,
            "price": price,
            "number": number,
            "details": details,
            "sold": False,
            "added_by": msg.from_user.id,
            "created_at": utcnow(),
        })
        added += 1
    if not added:
        return await msg.answer("❌ Invalid format. Use: <code>Country | Price | Number | Details</code>", parse_mode="HTML")
    await state.clear()
    await msg.answer(
        f"✅ Added <b>{added}</b> Telegram account(s) to automatic stock!",
        parse_mode="HTML",
        reply_markup=KB([B("📥 TG Stock", "adm:stock", style="primary")]),
    )


# ============================== custom panels & servers ==============================
async def render_panels(target):
    plist = await get_panels()
    lines = []
    rows = [
        [B("🌐 LSZ Market (Server 2)", "adm:lsz", style="success")],
        [B("🔑 Built-in Server Keys (S2/S3/SMM)", "adm:api", style="primary")],
    ]
    for p in plist:
        st = "🟢 ON" if p.get("active", True) else "🔴 OFF"
        lines.append(f"• <b>{esc(p['name'])}</b> ({p['kind']}) — {st} · +{float(p.get('profit') or 0):g}%")
        rows.append([
            B(f"{'✅' if p.get('active', True) else '❌'} {p['name'][:18]}", f"adm:ptog2:{p['id']}"),
            B("🗑 Delete", f"adm:pdel:{p['id']}", style="danger"),
        ])
    if not lines:
        lines = ["<i>No custom external panels added yet.</i>"]
    rows.append([B("➕ Add SMM v2 Panel", "adm:padd:smm_v2", style="success")])
    rows.append([B("⬅️ Back", "adm:home", style="primary")])
    await edit(
        target,
        f"🖥 <b>Panels &amp; Servers</b>\n{SEP}\n" + "\n".join(lines),
        KB(*rows),
    )


@router.callback_query(F.data == "adm:panels", IS_ADMIN)
async def panels_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_panels(cq)


@router.callback_query(F.data.startswith("adm:ptog2:"), IS_ADMIN)
async def panel_toggle(cq: CallbackQuery):
    pid = cq.data.split(":")[2]
    plist = await get_panels()
    for p in plist:
        if p["id"] == pid:
            p["active"] = not p.get("active", True)
            break
    await set_setting(panels=plist)
    await cq.answer("Updated")
    await render_panels(cq)


@router.callback_query(F.data.startswith("adm:pdel:"), IS_ADMIN)
async def panel_delete(cq: CallbackQuery):
    pid = cq.data.split(":")[2]
    plist = [p for p in await get_panels() if p["id"] != pid]
    await set_setting(panels=plist)
    await cq.answer("Deleted")
    await render_panels(cq)


@router.callback_query(F.data.startswith("adm:padd:"), IS_ADMIN)
async def panel_add_start(cq: CallbackQuery, state: FSMContext):
    kind = cq.data.split(":")[2]
    await cq.answer()
    await state.set_state(Adm.panel_name)
    await state.update_data(p_kind=kind)
    await edit(
        cq,
        "➕ <b>Add Custom Panel (1/4)</b>\nSend a display name for this panel (example: <code>Fast SMM</code>):",
        KB([B("❌ Cancel", "adm:panels", style="danger")]),
    )


@router.message(StateFilter(Adm.panel_name), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def panel_got_name(msg: Message, state: FSMContext):
    await state.update_data(p_name=msg.text.strip()[:40])
    await state.set_state(Adm.panel_url)
    await msg.answer("🌐 <b>Step 2/4:</b> Send the Panel API URL (example: <code>https://example.com/api/v2</code>):", parse_mode="HTML")


@router.message(StateFilter(Adm.panel_url), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def panel_got_url(msg: Message, state: FSMContext):
    url = msg.text.strip()
    if not url.startswith(("http://", "https://")):
        return await msg.answer("❌ URL must start with http:// or https://")
    await state.update_data(p_url=url)
    await state.set_state(Adm.panel_key)
    await msg.answer("🔑 <b>Step 3/4:</b> Send your Panel API Key:", parse_mode="HTML")


@router.message(StateFilter(Adm.panel_key), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def panel_got_key(msg: Message, state: FSMContext):
    key = msg.text.strip()
    await _del(msg)
    await state.update_data(p_key=key)
    await state.set_state(Adm.panel_profit)
    await msg.answer("📈 <b>Step 4/4:</b> Send your Profit % (example: <code>20</code>):", parse_mode="HTML")


@router.message(StateFilter(Adm.panel_profit), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def panel_got_profit(msg: Message, state: FSMContext):
    try:
        pct = float(msg.text.strip().replace("%", ""))
        assert 0 <= pct <= 1000
    except Exception:
        return await msg.answer("❌ Send a number between 0 and 1000.")
    d = await state.get_data()
    await state.clear()
    ok, bal, info = await panels.smm_v2_balance(d["p_url"], d["p_key"])
    plist = await get_panels()
    plist.append({
        "id": uuid.uuid4().hex[:8],
        "name": d["p_name"],
        "kind": d["p_kind"],
        "base_url": d["p_url"],
        "api_key": d["p_key"],
        "profit": round(pct, 2),
        "active": True,
    })
    await set_setting(panels=plist)
    note = f"💰 Live Balance: <b>{esc(bal)} {esc(info)}</b>" if ok else f"⚠️ Saved (balance check note: {esc(info)})"
    await msg.answer(
        f"✅ Panel <b>{esc(d['p_name'])}</b> added!\n{note}",
        parse_mode="HTML",
        reply_markup=KB([B("🖥 Panels & Servers", "adm:panels", style="primary")]),
    )


# ============================== TG API credentials & Real Account OTP Login ==============================
@router.callback_query(F.data == "adm:tgapi", IS_ADMIN)
async def tgapi_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    aid, ahash = await get_tg_api()
    await state.set_state(Adm.tg_api_id)
    await edit(
        cq,
        f"🔑 <b>Telegram API Credentials</b>\n{SEP}\n"
        f"• <b>Current API_ID:</b> <code>{esc(aid or 'Not Set')}</code>\n"
        f"• <b>Current API_HASH:</b> <code>{esc(mask(ahash))}</code>\n\n"
        "Send your numeric <b>API_ID</b> (from my.telegram.org):",
        KB([B("❌ Cancel", "adm:stock", style="danger")]),
    )


@router.message(StateFilter(Adm.tg_api_id), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def tgapi_got_id(msg: Message, state: FSMContext):
    raw = msg.text.strip()
    if not raw.isdigit():
        return await msg.answer("❌ API_ID must be numeric.")
    await state.update_data(new_api_id=raw)
    await state.set_state(Adm.tg_api_hash)
    await msg.answer("🔑 Now send your <b>API_HASH</b>:", parse_mode="HTML")


@router.message(StateFilter(Adm.tg_api_hash), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def tgapi_got_hash(msg: Message, state: FSMContext):
    ahash = msg.text.strip()
    await _del(msg)
    d = await state.get_data()
    await state.clear()
    await set_setting(tg_api_id=d["new_api_id"], tg_api_hash=ahash)
    await msg.answer(
        "✅ <b>Telegram API_ID &amp; API_HASH saved!</b>",
        parse_mode="HTML",
        reply_markup=KB([B("📥 TG Stock", "adm:stock", style="primary")]),
    )


@router.callback_query(F.data == "adm:stlogin", IS_ADMIN)
async def stlogin_start(cq: CallbackQuery, state: FSMContext):
    aid, ahash = await get_tg_api()
    if not aid or not ahash:
        await cq.answer("Set API_ID & API_HASH first!", show_alert=True)
        return await tgapi_prompt(cq, state)
    await cq.answer()
    await state.set_state(Adm.st_country)
    await edit(
        cq,
        f"📲 <b>Add Real Telegram Account (1/4)</b>\n{SEP}\n"
        "Send the <b>Country Name</b> (with flag if you want):\n"
        "<i>Example: <code>India (2026)</code> or <code>USA (2025)</code></i>",
        KB([B("❌ Cancel", "adm:stock", style="danger")]),
    )


@router.message(StateFilter(Adm.st_country), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def stlogin_country(msg: Message, state: FSMContext):
    await state.update_data(st_country=msg.text.strip()[:40])
    await state.set_state(Adm.st_price)
    await msg.answer(
        "💰 <b>Step 2/4:</b> Send the selling price in ₹ (example: <code>45</code>):",
        parse_mode="HTML",
        reply_markup=KB([B("❌ Cancel", "adm:stock", style="danger")]),
    )


@router.message(StateFilter(Adm.st_price), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def stlogin_price(msg: Message, state: FSMContext):
    try:
        price = round(float(msg.text.strip().replace("₹", "")), 2)
        assert price > 0
    except Exception:
        return await msg.answer("❌ Send a valid price greater than 0.")
    await state.update_data(st_price=price)
    await state.set_state(Adm.st_phone)
    await msg.answer(
        "📞 <b>Step 3/4:</b> Send the Telegram <b>Phone Number</b> with country code:\n"
        "<i>Example: <code>+919876543210</code></i>",
        parse_mode="HTML",
        reply_markup=KB([B("❌ Cancel", "adm:stock", style="danger")]),
    )


@router.message(StateFilter(Adm.st_phone), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def stlogin_phone(msg: Message, state: FSMContext):
    aid, ahash = await get_tg_api()
    phone = tg_session.normalize_phone(msg.text)
    wait = await msg.answer("⏳ <i>Sending OTP to this number...</i>", parse_mode="HTML")
    ok, info = await tg_session.start_login(msg.from_user.id, phone, aid, ahash)
    if not ok:
        return await edit(wait, info, KB([B("🔄 Try Again", "adm:stlogin", style="primary")], [B("❌ Cancel", "adm:stock", style="danger")]))
    await state.update_data(st_phone=phone)
    await state.set_state(Adm.st_otp)
    await edit(
        wait,
        f"{info}\n\n💬 <b>Step 4/4:</b> Enter the <b>OTP code</b> you received on that Telegram account:",
        KB([B("❌ Cancel", "adm:stock", style="danger")]),
    )


async def _save_real_account(msg, state, session_str, password=""):
    d = await state.get_data()
    await state.clear()
    await tg_stock.insert_one({
        "country": d["st_country"],
        "price": d["st_price"],
        "number": d["st_phone"],
        "session": session_str,
        "password": password,
        "details": f"2FA: {password}" if password else "No 2FA (Direct Login)",
        "sold": False,
        "added_by": msg.from_user.id,
        "created_at": utcnow(),
    })
    twofa_note = f"🔐 <b>2FA Saved:</b> <code>{esc(password)}</code>" if password else "🔓 <b>2FA:</b> None (Direct Login)"
    await msg.answer(
        f"✅ <b>Real Account Added to Stock!</b>\n{SEP}\n"
        f"• <b>Country:</b> {esc(d['st_country'])}\n"
        f"• <b>Number:</b> <code>{esc(d['st_phone'])}</code>\n"
        f"• <b>Price:</b> {fmt_curr(d['st_price'])}\n"
        f"• {twofa_note}\n\n"
        "<i>Buyers can now purchase it and fetch live OTP directly in the bot.</i>",
        parse_mode="HTML",
        reply_markup=KB(
            [B("➕ Add Another Account", "adm:stlogin", style="success")],
            [B("📥 TG Stock", "adm:stock", style="primary")],
        ),
    )


@router.message(StateFilter(Adm.st_otp), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def stlogin_otp(msg: Message, state: FSMContext):
    status, session_str, info = await tg_session.verify_otp(msg.from_user.id, msg.text)
    if status == "ok":
        return await _save_real_account(msg, state, session_str, password="")
    if status == "2fa_needed":
        await state.set_state(Adm.st_2fa)
        return await msg.answer(
            "🔐 <b>2-Step Verification Detected!</b>\n"
            "Send the <b>2FA Password</b> of this account:",
            parse_mode="HTML",
            reply_markup=KB([B("❌ Cancel", "adm:stock", style="danger")]),
        )
    if status == "bad_code":
        return await msg.answer(info, parse_mode="HTML")
    await state.clear()
    await msg.answer(info, parse_mode="HTML", reply_markup=KB([B("📥 TG Stock", "adm:stock", style="primary")]))


@router.message(StateFilter(Adm.st_2fa), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def stlogin_2fa(msg: Message, state: FSMContext):
    pw = msg.text.strip()
    await _del(msg)
    status, session_str, info = await tg_session.verify_2fa(msg.from_user.id, pw)
    if status == "ok":
        return await _save_real_account(msg, state, session_str, password=pw)
    if status == "bad_2fa":
        return await msg.answer(info, parse_mode="HTML")
    await state.clear()
    await msg.answer(info, parse_mode="HTML", reply_markup=KB([B("📥 TG Stock", "adm:stock", style="primary")]))


# ============================== LSZ Market (Server 2) ==============================

async def render_lsz(target, check_bal=False):
    url, tok, rate = await get_lsz_config()
    pct = float((await get_settings())["profit"].get("s2", 0.0) or 0.0)
    extra = await get_lsz_extra_inr()
    bal_line = "<i>Tap Check Balance below to fetch live wallet</i>"
    if tok and check_bal:
        ok, bal, cur, err = await lzt.get_balance()
        if ok:
            bal_line = f"💰 <b>Live Wallet:</b> <b>{bal:g} {esc(cur)}</b>"
        else:
            bal_line = f"⚠️ <b>Balance Check:</b> <code>{esc(err)}</code>"
    elif not tok:
        bal_line = "<i>Add your LSZ / LZT Market Bearer Token to activate Server 2.</i>"
    rate_txt = f"₹{rate:g} per unit (custom)" if rate > 0 else "Auto Live FX (USD/RUB → INR)"
    text = (
        f"🌐 <b>Server 2 — LSZ Market Panel</b>\n{SEP}\n"
        f"• <b>Token:</b> <code>{esc(mask(tok))}</code>\n"
        f"• <b>API URL:</b> <code>{esc(url)}</code>\n"
        f"• <b>Profit % (Server 2):</b> <b>{pct:g}%</b>\n"
        f"• <b>Flat Markup (Default):</b> <b>+₹{extra:g}</b>\n"
        f"• <b>FX Rate:</b> <i>{esc(rate_txt)}</i>\n"
        f"• {bal_line}"
    )
    rows = [
        [B("🔑 Set LSZ API Token", "adm:lsz_tok", style="success")],
        [B("🌍 Set Country Prices (₹)", "adm:cty:0", style="success"), B(f"➕ Markup (+₹{extra:g})", "adm:lsz_extra", style="primary")],
        [B("📈 Set Server 2 Profit %", "adm:pset:s2", style="primary"), B("💱 Set INR Rate", "adm:lsz_rate", style="primary")],
        [B("🌐 Set LSZ API URL", "adm:lsz_url"), B("🔄 Check Balance", "adm:lsz_chk")],
    ]
    if tok:
        rows.append([B("🗑 Remove LSZ Token", "adm:lsz_del", style="danger")])
    rows.append([B("⬅️ Admin Home", "adm:home", style="primary")])
    await edit(target, text, KB(*rows))


@router.callback_query(F.data == "adm:lsz", IS_ADMIN)
async def lsz_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await render_lsz(cq, check_bal=False)


@router.callback_query(F.data == "adm:lsz_chk", IS_ADMIN)
async def lsz_check_bal(cq: CallbackQuery):
    await cq.answer("Checking LSZ wallet...")
    await render_lsz(cq, check_bal=True)


@router.callback_query(F.data == "adm:lsz_del", IS_ADMIN)
async def lsz_del_tok(cq: CallbackQuery):
    await set_setting(lsz_api_token="")
    await cq.answer("Token removed")
    await render_lsz(cq, check_bal=False)


@router.callback_query(F.data == "adm:lsz_tok", IS_ADMIN)
async def lsz_tok_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.lsz_token)
    await edit(
        cq,
        f"🔑 <b>Set LSZ / LZT Market API Token</b>\n{SEP}\n"
        "Paste your API Bearer Token from your LSZ / LZT Market account settings.\n"
        "<i>Your message will be deleted right away for security.</i>",
        KB([B("❌ Cancel", "adm:lsz", style="danger")]),
    )


@router.message(StateFilter(Adm.lsz_token), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def lsz_tok_save(msg: Message, state: FSMContext):
    tok = msg.text.strip()
    await _del(msg)
    if len(tok) < 12:
        return await msg.answer("❌ Token looks too short. Send the full API token.")
    wait = await msg.answer("⏳ <i>Verifying LSZ Market token...</i>", parse_mode="HTML")
    url, _, _ = await get_lsz_config()
    ok, bal, cur, err = await lzt.get_balance(token=tok, base_url=url)
    if not ok and ("invalid" in err.lower() or "token" in err.lower() or "401" in err or "403" in err):
        return await edit(
            wait,
            f"❌ <b>Token rejected:</b> <code>{esc(err)}</code>\nSend a valid token:",
            KB([B("❌ Cancel", "adm:lsz", style="danger")]),
        )
    await state.clear()
    await set_setting(lsz_api_token=tok)
    note = (
        f"💰 <b>Live LSZ Wallet:</b> <b>{bal:g} {esc(cur)}</b>"
        if ok
        else f"⚠️ Saved! Balance note: <code>{esc(err)}</code>"
    )
    await edit(
        wait,
        f"✅ <b>LSZ Market Token Saved!</b>\nServer 2 is now live for all users.\n{note}",
        KB([B("🌐 LSZ Market Settings", "adm:lsz", style="primary")]),
    )


@router.callback_query(F.data == "adm:lsz_url", IS_ADMIN)
async def lsz_url_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.lsz_url)
    await edit(
        cq,
        "🌐 <b>Set LSZ Market API URL</b>\n"
        "Default: <code>https://prod-api.lzt.market</code>\nSend the new URL:",
        KB([B("❌ Cancel", "adm:lsz", style="danger")]),
    )


@router.message(StateFilter(Adm.lsz_url), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def lsz_url_save(msg: Message, state: FSMContext):
    url = msg.text.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        return await msg.answer("❌ URL must start with http:// or https://")
    await state.clear()
    await set_setting(lsz_api_url=url)
    await msg.answer(
        f"✅ <b>LSZ API URL saved:</b> <code>{esc(url)}</code>",
        parse_mode="HTML",
        reply_markup=KB([B("🌐 LSZ Market Settings", "adm:lsz", style="primary")]),
    )


@router.callback_query(F.data == "adm:lsz_rate", IS_ADMIN)
async def lsz_rate_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.lsz_rate)
    await edit(
        cq,
        "💱 <b>Set Custom INR Conversion Rate</b>\n"
        "Send <code>0</code> for automatic live USD/RUB → INR conversion,\n"
        "or send a fixed rate (example: <code>1.0</code> if 1 RUB = ₹1, or <code>88</code> for USD).",
        KB([B("❌ Cancel", "adm:lsz", style="danger")]),
    )


@router.message(StateFilter(Adm.lsz_rate), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def lsz_rate_save(msg: Message, state: FSMContext):
    try:
        r = float(msg.text.strip())
        assert 0 <= r <= 1000
    except Exception:
        return await msg.answer("❌ Send 0 (Auto) or a positive number.")
    await state.clear()
    await set_setting(lsz_inr_rate=r)
    lbl = "Auto Live FX" if r == 0 else f"₹{r:g}"
    await msg.answer(
        f"✅ <b>FX Rate updated:</b> <b>{lbl}</b>",
        parse_mode="HTML",
        reply_markup=KB([B("🌐 LSZ Market Settings", "adm:lsz", style="primary")]),
    )

# ============================== WhatsApp Stock (Server 3) ==============================

class WAAdmState(StatesGroup):
    wa_country = State()
    wa_price = State()
    wa_phone = State()
    wa_details = State()

@router.callback_query(F.data == "adm:wastock", IS_ADMIN)
async def wastock_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    from db import wa_stock
    unsold = await wa_stock.find({"sold": {"$ne": True}}).to_list(500)
    counts = {}
    for item in unsold:
        c = f"{item.get('country', 'Other')} (₹{float(item.get('price') or 0):g})"
        counts[c] = counts.get(c, 0) + 1
    lines = [f"• <b>{esc(k)}:</b> {v} left" for k, v in counts.items()] if counts else ["<i>No manual WhatsApp accounts added yet.</i>"]
    await edit(
        cq,
        f"💬 <b>Server 3 — WhatsApp Account Stock ({len(unsold)} total)</b>\n{SEP}\n" + "\n".join(lines),
        KB(
            [B("➕ Add WhatsApp Account", "adm:wastadd", style="success")],
            [B("🗑 Clear All Unsold WA Stock", "adm:wastclr", style="danger")] if unsold else [],
            [B("⬅️ Back", "adm:home", style="primary")],
        ),
    )

@router.callback_query(F.data == "adm:wastadd", IS_ADMIN)
async def wastadd_start(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(WAAdmState.wa_country)
    await edit(
        cq,
        f"💬 <b>Add WhatsApp Account (1/4)</b>\n{SEP}\n"
        "Send the <b>Country Name</b> (with flag if you want):\n"
        "<i>Example: <code>India 🇮🇳</code> or <code>Indonesia 🇮🇩</code></i>",
        KB([B("❌ Cancel", "adm:wastock", style="danger")]),
    )

@router.message(StateFilter(WAAdmState.wa_country), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def wastadd_country(msg: Message, state: FSMContext):
    await state.update_data(wa_country=msg.text.strip()[:40])
    await state.set_state(WAAdmState.wa_price)
    await msg.answer("💰 <b>Step 2/4:</b> Send the selling price in ₹ (example: <code>30</code>):", parse_mode="HTML")

@router.message(StateFilter(WAAdmState.wa_price), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def wastadd_price(msg: Message, state: FSMContext):
    try:
        price = round(float(msg.text.strip().replace("₹", "")), 2)
        assert price > 0
    except Exception:
        return await msg.answer("❌ Send a valid price greater than 0.")
    await state.update_data(wa_price=price)
    await state.set_state(WAAdmState.wa_phone)
    await msg.answer("📞 <b>Step 3/4:</b> Send the WhatsApp <b>Phone Number</b>:\n<i>Example: <code>+628123456789</code></i>", parse_mode="HTML")

@router.message(StateFilter(WAAdmState.wa_phone), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def wastadd_phone(msg: Message, state: FSMContext):
    await state.update_data(wa_phone=msg.text.strip())
    await state.set_state(WAAdmState.wa_details)
    await msg.answer("📝 <b>Step 4/4:</b> Send Account Details / Session / 2FA / Instructions:", parse_mode="HTML")

@router.message(StateFilter(WAAdmState.wa_details), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def wastadd_save(msg: Message, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    from db import wa_stock
    await wa_stock.insert_one({
        "country": d["wa_country"],
        "price": d["wa_price"],
        "number": d["wa_phone"],
        "details": msg.text.strip(),
        "sold": False,
        "added_by": msg.from_user.id,
        "created_at": utcnow(),
    })
    await msg.answer(
        f"✅ <b>WhatsApp Account Added to Stock!</b>\n{SEP}\n"
        f"• <b>Country:</b> {esc(d['wa_country'])}\n"
        f"• <b>Number:</b> <code>{esc(d['wa_phone'])}</code>\n"
        f"• <b>Price:</b> {fmt_curr(d['wa_price'])}\n\n"
        "<i>Users can now buy this WhatsApp account instantly from the bot.</i>",
        parse_mode="HTML",
        reply_markup=KB([B("💬 WA Stock", "adm:wastock", style="primary")]),
    )

@router.callback_query(F.data == "adm:wastclr", IS_ADMIN)
async def wastclr_all(cq: CallbackQuery):
    from db import wa_stock
    await wa_stock.delete_many({"sold": {"$ne": True}})
    await cq.answer("All unsold WhatsApp stock cleared", show_alert=True)
    await wastock_menu(cq, None)


# ============================== Country Pricing (Server 2) ==============================

async def render_country_prices(target, page=0, query=None):
    from utils import chunk
    rows, _err = await lzt.list_countries()
    custom_prices = await get_all_country_prices()
    global_pct = await lzt.profit_pct("s2")
    extra_inr = await get_lsz_extra_inr()

    items = [
        {
            "cc": r["country_code"],
            "name": r["country_name"],
            "cur_price": r["my_price"],
            "is_custom": r["is_custom"],
            "flag": lzt.flag_for(r["country_code"]),
        }
        for r in (rows or [])
    ]

    if query:
        q = str(query).lower().strip()
        items = [x for x in items if q in x["cc"].lower() or q in x["name"].lower()]
        if not items:
            return await edit(
                target,
                f"❌ <b>No countries found for:</b> <code>{esc(query)}</code>",
                KB([B("🔎 Search Again", "adm:cty_search", style="primary")], [B("⬅️ All Countries", "adm:cty:0", style="primary")]),
            )

    PER_PAGE = 10
    pages = max(1, (len(items) + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages - 1))

    shown = items[page * PER_PAGE : (page + 1) * PER_PAGE]
    btns = []
    for x in shown:
        star = " ⭐️" if x["is_custom"] else ""
        p_txt = f"₹{x['cur_price']:g}" if x["cur_price"] is not None else "Live"
        label = f"{x['flag']} {x['name'][:12]} · {p_txt}{star}"
        btns.append(B(label[:64], f"adm:cty_edit:{x['cc']}"))

    kb_rows = chunk(btns, 2)
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(B("⬅️ Prev", f"adm:cty:{page - 1}"))
        nav.append(B(f"{page + 1}/{pages}", "adm:noop"))
        if page < pages - 1:
            nav.append(B("Next ➡️", f"adm:cty:{page + 1}"))
        kb_rows.append(nav)

    custom_count = len(custom_prices)
    total_count = len(rows or [])

    kb_rows.append([B("🔎 Search Country", "adm:cty_search", style="primary"), B("🔄 Reset All Prices", "adm:cty_reset_all", style="danger")])
    kb_rows.append([B(f"➕ Flat Markup (+₹{extra_inr:g})", "adm:lsz_extra", style="primary")])
    kb_rows.append([B("🌐 Server 2 Menu", "adm:lsz", style="primary"), B("🏠 Admin Home", "adm:home", style="primary")])

    head = f"🔍 <b>Search:</b> <code>{esc(query)}</code>" if query else "🌍 <b>Server 2 — Country Pricing (A–Z)</b>"
    text = (
        f"{head}\n{SEP}\n"
        f"• <b>Default Markup:</b> <b>+₹{extra_inr:g}</b> + <b>{global_pct:g}%</b> on panel rate\n"
        f"• <b>Custom Prices Set:</b> <b>{custom_count} / {total_count}</b> countries ⭐️\n"
        f"• <b>Page:</b> {page + 1}/{pages}\n{SEP}\n"
        "<i>Tap any country below to check live cost & set custom ₹ price:</i>"
    )
    await edit(target, text, KB(*kb_rows))


async def render_country_edit(target, cc):
    from db import get_country_price, profit_pct

    cc = str(cc).upper().strip()
    name = lzt._catalog_name(cc)
    flag = lzt.flag_for(cc)
    global_pct = await profit_pct("s2")
    extra_inr = await get_lsz_extra_inr()

    # Probe live market price for this country
    live_items, live_total, _, _ = await lzt.country_listings(cc, page=1, cat="all")
    if live_items:
        base_inr = live_items[0]["inr_cost"]
        live_usd = live_items[0]["lzt_price"]
        cost_line = f"₹{base_inr:g} (${live_usd:g} · {live_total:,} live)"
    else:
        base_inr = lzt._catalog_base_cost(cc)
        cost_line = f"~₹{base_inr:g} (0 live right now)"

    default_price = round(with_profit(base_inr, global_pct, whole=True) + extra_inr, 2)
    custom_price = await get_country_price(cc)
    is_custom = custom_price is not None and custom_price > 0
    cur_price = custom_price if is_custom else default_price
    profit_margin = round(cur_price - base_inr, 2)

    status_badge = "⭐️ <b>(Custom Price Set)</b>" if is_custom else f"<i>(Panel + ₹{extra_inr:g})</i>"

    text = (
        f"🌍 <b>Country Pricing: {flag} {esc(name)} ({cc})</b>\n{SEP}\n"
        f"• <b>Live Panel Cost:</b> {cost_line}\n"
        f"• <b>Default Selling Price:</b> ₹{default_price:g} (+₹{extra_inr:g}, +{global_pct:g}%)\n"
        f"• <b>Current Selling Price:</b> <b>₹{cur_price:g}</b> {status_badge}\n"
        f"• <b>Your Profit Margin:</b> <b>+₹{profit_margin:g}</b> per account\n{SEP}\n"
        "<i>Tap a quick preset below or enter an exact custom ₹ price:</i>"
    )

    presets = []
    base_int = int(round(base_inr))
    for delta in [10, 20, 30, 50]:
        p = base_int + delta
        if p != cur_price:
            presets.append(B(f"₹{p}", f"adm:cty_quick:{cc}:{p}"))

    rows = []
    if presets:
        rows.append(presets[:4])
    rows.append([B("✏️ Enter Custom ₹ Price", f"adm:cty_prompt:{cc}", style="success")])
    if is_custom:
        rows.append([B("🔄 Reset to Default (Remove Custom)", f"adm:cty_reset:{cc}", style="danger")])
    rows.append([B("⬅️ Back to Countries", "adm:cty:0", style="primary"), B("🏠 Admin Home", "adm:home", style="primary")])

    await edit(target, text, KB(*rows))


@router.callback_query(F.data.startswith("adm:cty:"), IS_ADMIN)
async def country_prices_page(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    page = int(cq.data.split(":")[2])
    await render_country_prices(cq, page=page)


@router.callback_query(F.data.startswith("adm:cty_edit:"), IS_ADMIN)
async def country_edit_view(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    cc = cq.data.split(":")[2]
    await render_country_edit(cq, cc)


@router.callback_query(F.data.startswith("adm:cty_quick:"), IS_ADMIN)
async def country_quick_set(cq: CallbackQuery):
    _, _, cc, price_str = cq.data.split(":")
    price = float(price_str)
    await set_country_price(cc, price)
    await cq.answer(f"✅ {cc} price set to ₹{price:g}!", show_alert=True)
    await render_country_edit(cq, cc)


@router.callback_query(F.data.startswith("adm:cty_reset:"), IS_ADMIN)
async def country_reset(cq: CallbackQuery):
    cc = cq.data.split(":")[2]
    await set_country_price(cc, None)
    await cq.answer(f"✅ {cc} reset to default pricing!", show_alert=True)
    await render_country_edit(cq, cc)


@router.callback_query(F.data == "adm:cty_reset_all", IS_ADMIN)
async def country_reset_all_prompt(cq: CallbackQuery):
    await cq.answer()
    await edit(
        cq,
        f"⚠️ <b>Reset All Country Prices?</b>\n{SEP}\n"
        "This will remove all custom country prices and return every country to the default Server 2 profit % formula.\n\n"
        "Are you sure?",
        KB(
            [B("✅ Yes, Reset All", "adm:cty_reset_all_confirm", style="danger")],
            [B("❌ Cancel", "adm:cty:0", style="primary")],
        ),
    )


@router.callback_query(F.data == "adm:cty_reset_all_confirm", IS_ADMIN)
async def country_reset_all_run(cq: CallbackQuery):
    await reset_all_country_prices()
    await cq.answer("✅ All country prices reset to default!", show_alert=True)
    await render_country_prices(cq, page=0)


@router.callback_query(F.data.startswith("adm:cty_prompt:"), IS_ADMIN)
async def country_prompt(cq: CallbackQuery, state: FSMContext):
    from lzt import _catalog_name, _catalog_base_cost
    from flags import flag_for
    from db import get_country_price
    await cq.answer()
    cc = cq.data.split(":")[2]
    name = _catalog_name(cc)
    flag = flag_for(cc)
    base_inr = _catalog_base_cost(cc)
    cur = await get_country_price(cc)
    await state.set_state(Adm.cty_price)
    await state.set_data({"cc": cc})
    await edit(
        cq,
        f"✏️ <b>Set Price for {flag} {esc(name)} ({cc})</b>\n{SEP}\n"
        f"• <b>Base Market Cost:</b> ₹{base_inr:g}\n"
        f"• <b>Current Price:</b> ₹{cur or base_inr:g}\n\n"
        "<i>Send the new selling price in ₹ INR:</i>\n"
        "(Example: <code>25</code> or <code>30.5</code>)",
        KB([B("❌ Cancel", f"adm:cty_edit:{cc}", style="danger")]),
    )


@router.message(StateFilter(Adm.cty_price), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def country_price_save(msg: Message, state: FSMContext):
    data = await state.get_data()
    cc = data.get("cc")
    if not cc:
        await state.clear()
        return await msg.answer("❌ Session expired. Please open Admin Panel again.")
    raw = msg.text.replace("₹", "").replace("$", "").strip()
    try:
        val = round(float(raw), 2)
        if val <= 0 or val > 100000:
            raise ValueError()
    except Exception:
        return await msg.answer("❌ Invalid price. Send a positive number (e.g. <code>25</code> or <code>35.5</code>).")
    await state.clear()
    await set_country_price(cc, val)
    from lzt import _catalog_name
    from flags import flag_for
    name = _catalog_name(cc)
    flag = flag_for(cc)
    await msg.answer(
        f"✅ <b>{flag} {esc(name)} ({cc})</b> price updated to <b>₹{val:g}</b>!\n"
        f"<i>Accounts from this country will now sell at ₹{val:g}.</i>",
        parse_mode="HTML",
        reply_markup=KB(
            [B("✏️ Edit This Country", f"adm:cty_edit:{cc}", style="primary"), B("🌍 All Countries", "adm:cty:0", style="success")],
            [B("⚙️ Admin Panel", "adm:home", style="primary")],
        ),
    )


@router.callback_query(F.data == "adm:cty_search", IS_ADMIN)
async def country_search_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.cty_search)
    await edit(
        cq,
        f"🔎 <b>Search Country to Change Price</b>\n{SEP}\n"
        "<i>Send country code (e.g. <code>IN</code>, <code>US</code>) or name (e.g. <code>India</code>):</i>",
        KB([B("⬅️ Back to Country Prices", "adm:cty:0", style="primary")]),
    )


@router.message(StateFilter(Adm.cty_search), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def country_search_run(msg: Message, state: FSMContext):
    await state.clear()
    await render_country_prices(msg, page=0, query=msg.text.strip())


@router.callback_query(F.data == "adm:noop", IS_ADMIN)
async def adm_noop(cq: CallbackQuery):
    await cq.answer()


# ============================== Server 2 Flat Markup (+₹30) ==============================

@router.callback_query(F.data == "adm:lsz_extra", IS_ADMIN)
async def lsz_extra_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    cur = await get_lsz_extra_inr()
    await state.set_state(Adm.lsz_extra)
    await edit(
        cq,
        f"➕ <b>Server 2 Flat Markup (₹)</b>\n{SEP}\n"
        f"• <b>Current Markup:</b> <b>+₹{cur:g}</b>\n\n"
        "This amount is automatically added on top of the panel price for all countries that do not have a custom country price set.\n\n"
        "<i>Send the new markup in ₹ (example: <code>30</code>, <code>20</code>, or <code>0</code>):</i>",
        KB([B("❌ Cancel", "adm:lsz", style="danger")]),
    )


@router.message(StateFilter(Adm.lsz_extra), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def lsz_extra_save(msg: Message, state: FSMContext):
    raw = msg.text.replace("₹", "").strip()
    try:
        val = round(float(raw), 2)
        if val < 0 or val > 10000:
            raise ValueError()
    except Exception:
        return await msg.answer("❌ Send a valid amount between 0 and 10000 (e.g. <code>30</code>).")
    await state.clear()
    await set_setting(lsz_extra_inr=val)
    await msg.answer(
        f"✅ Server 2 default markup updated to <b>+₹{val:g}</b>!\n"
        "<i>Custom country prices already set remain unchanged.</i>",
        parse_mode="HTML",
        reply_markup=KB([B("🌐 Server 2 Menu", "adm:lsz", style="success")], [B("⚙️ Admin Panel", "adm:home", style="primary")]),
    )


# ============================== User Balances Checker ==============================

async def render_user_balances(target, page=0, paid_only=False, query=None):
    all_users = await users.find({}).to_list(10000)
    total_users = len(all_users)
    paid_users = [u for u in all_users if float(u.get("balance") or 0) > 0]
    total_wallet = round(sum(float(u.get("balance") or 0) for u in all_users), 2)

    pool = paid_users if paid_only else all_users
    if query:
        q = str(query).lower().strip().lstrip("@")
        pool = [
            u for u in all_users
            if q in str(u.get("_id") or "").lower()
            or q in str(u.get("username") or "").lower()
            or q in str(u.get("name") or "").lower()
        ]
        if not pool:
            return await edit(
                target,
                f"❌ <b>No users found for:</b> <code>{esc(query)}</code>",
                KB([B("🔎 Search Again", "adm:usearch", style="primary")], [B("⬅️ All Users", "adm:users:0", style="primary")]),
            )

    pool.sort(key=lambda u: (-float(u.get("balance") or 0), str(u.get("name") or "").lower()))

    PER_PAGE = 10
    pages = max(1, (len(pool) + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages - 1))
    shown = pool[page * PER_PAGE : (page + 1) * PER_PAGE]

    lines = []
    btns = []
    for idx, u in enumerate(shown, start=page * PER_PAGE + 1):
        uid = u.get("_id")
        bal = float(u.get("balance") or 0)
        name = str(u.get("name") or "User").strip()
        uname = f"@{u['username']}" if u.get("username") else "No username"
        lines.append(
            f"{idx}. <b>{esc(name[:18])}</b> (<code>{uid}</code> · {esc(uname)}) — <b>{fmt_curr(bal)}</b>"
        )
        btns.append(B(f"{name[:14]} · ₹{bal:g}", f"adm:uview:{uid}"))

    from utils import chunk
    kb_rows = chunk(btns, 2)

    prefix = "adm:users_paid" if paid_only else "adm:users"
    if pages > 1 and not query:
        nav = []
        if page > 0:
            nav.append(B("⬅️ Prev", f"{prefix}:{page - 1}"))
        nav.append(B(f"{page + 1}/{pages}", "adm:noop"))
        if page < pages - 1:
            nav.append(B("Next ➡️", f"{prefix}:{page + 1}"))
        kb_rows.append(nav)

    toggle_btn = (
        B("👥 Show All Users", "adm:users:0", style="primary")
        if paid_only
        else B(f"💵 Paid Only ({len(paid_users)})", "adm:users_paid:0", style="success")
    )
    kb_rows.append([B("🔎 Search User", "adm:usearch", style="primary"), toggle_btn])
    kb_rows.append([B("🔄 Refresh", f"{prefix}:{page}"), B("🏠 Admin Home", "adm:home", style="primary")])

    head = f"🔍 <b>User Search:</b> <code>{esc(query)}</code>" if query else ("💵 <b>Users With Balance</b>" if paid_only else "👥 <b>All Bot Users & Balances</b>")
    body = "\n".join(lines) if lines else "<i>No users found.</i>"
    text = (
        f"{head}\n{SEP}\n"
        f"• <b>Total Users:</b> {total_users:,} ({len(paid_users)} with balance)\n"
        f"• <b>Total Bot Wallet Sum:</b> <b>{fmt_curr(total_wallet)}</b>\n"
        f"• <b>Page:</b> {page + 1}/{pages}\n{SEP}\n"
        f"{body}\n{SEP}\n"
        "<i>Tap any user button below to manage or edit their balance:</i>"
    )
    await edit(target, text, KB(*kb_rows))


async def render_user_detail(target, uid):
    try:
        uid_int = int(uid)
    except Exception:
        uid_int = uid
    u = await users.find_one({"_id": uid_int})
    if not u:
        return await edit(target, "❌ <b>User not found.</b>", KB([B("⬅️ Back to Users", "adm:users:0", style="primary")]))
    bal = float(u.get("balance") or 0)
    name = str(u.get("name") or "User")
    uname = f"@{esc(u['username'])}" if u.get("username") else "N/A"
    tg_cnt = await orders.count_documents({"user_id": uid_int})
    smm_cnt = await smm_orders.count_documents({"user_id": uid_int})
    joined = u.get("joined")
    joined_str = joined.strftime("%d %b %Y %H:%M UTC") if hasattr(joined, "strftime") else str(joined or "N/A")

    text = (
        f"👤 <b>User Account Details</b>\n{SEP}\n"
        f"• <b>Name:</b> <a href='tg://user?id={uid_int}'>{esc(name)}</a>\n"
        f"• <b>Username:</b> {uname}\n"
        f"• <b>User ID:</b> <code>{uid_int}</code>\n"
        f"• <b>Wallet Balance:</b> <b>{fmt_curr(bal)}</b>\n"
        f"• <b>Account Orders:</b> {tg_cnt} | <b>SMM Orders:</b> {smm_cnt}\n"
        f"• <b>Joined:</b> {esc(joined_str)}"
    )
    kb = KB(
        [B("➕ Credit ₹", f"adm:uadd:{uid_int}", style="success"), B("➖ Debit ₹", f"adm:usub:{uid_int}", style="danger")],
        [B("🔄 Refresh", f"adm:uview:{uid_int}"), B("⬅️ Back to Users", "adm:users:0", style="primary")],
        [B("🏠 Admin Home", "adm:home", style="primary")],
    )
    await edit(target, text, kb)


@router.callback_query(F.data.startswith("adm:users:"), IS_ADMIN)
async def adm_users_page(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    page = int(cq.data.split(":")[2])
    await render_user_balances(cq, page=page, paid_only=False)


@router.callback_query(F.data.startswith("adm:users_paid:"), IS_ADMIN)
async def adm_users_paid_page(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    page = int(cq.data.split(":")[2])
    await render_user_balances(cq, page=page, paid_only=True)


@router.callback_query(F.data.startswith("adm:uview:"), IS_ADMIN)
async def adm_user_view(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    uid = cq.data.split(":")[2]
    await render_user_detail(cq, uid)


@router.callback_query(F.data == "adm:usearch", IS_ADMIN)
async def adm_user_search_prompt(cq: CallbackQuery, state: FSMContext):
    await cq.answer()
    await state.set_state(Adm.user_search)
    await edit(
        cq,
        f"🔎 <b>Search Bot User</b>\n{SEP}\n"
        "<i>Send User ID (e.g. <code>8841468118</code>), @username, or name:</i>",
        KB([B("⬅️ Back to Users", "adm:users:0", style="primary")]),
    )


@router.message(StateFilter(Adm.user_search), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def adm_user_search_run(msg: Message, state: FSMContext):
    await state.clear()
    await render_user_balances(msg, page=0, query=msg.text.strip())


@router.callback_query(F.data.startswith("adm:uadd:"), IS_ADMIN)
async def adm_user_add_prompt(cq: CallbackQuery, state: FSMContext):
    uid = cq.data.split(":")[2]
    await cq.answer()
    await state.set_state(Adm.user_bal_edit)
    await state.set_data({"uid": uid, "mode": "add"})
    await edit(
        cq,
        f"➕ <b>Credit Balance to User <code>{uid}</code></b>\n{SEP}\n"
        "<i>Send the ₹ amount to add (example: <code>100</code>):</i>",
        KB([B("❌ Cancel", f"adm:uview:{uid}", style="danger")]),
    )


@router.callback_query(F.data.startswith("adm:usub:"), IS_ADMIN)
async def adm_user_sub_prompt(cq: CallbackQuery, state: FSMContext):
    uid = cq.data.split(":")[2]
    await cq.answer()
    await state.set_state(Adm.user_bal_edit)
    await state.set_data({"uid": uid, "mode": "sub"})
    await edit(
        cq,
        f"➖ <b>Debit Balance from User <code>{uid}</code></b>\n{SEP}\n"
        "<i>Send the ₹ amount to deduct (example: <code>50</code>):</i>",
        KB([B("❌ Cancel", f"adm:uview:{uid}", style="danger")]),
    )


@router.message(StateFilter(Adm.user_bal_edit), IS_ADMIN, F.text, ~F.text.startswith("/"))
async def adm_user_bal_save(msg: Message, state: FSMContext):
    data = await state.get_data()
    uid = data.get("uid")
    mode = data.get("mode")
    if not uid:
        await state.clear()
        return await msg.answer("❌ Session expired.")
    try:
        amt = round(float(msg.text.replace("₹", "").strip()), 2)
        if amt <= 0:
            raise ValueError()
    except Exception:
        return await msg.answer("❌ Send a valid positive amount (e.g. <code>50</code>).")
    await state.clear()
    uid_int = int(uid)
    await (admin_credit if mode == "add" else admin_debit)(uid_int, amt)
    nb = float(((await users.find_one({"_id": uid_int})) or {}).get("balance") or 0)
    await msg.answer(
        f"✅ {'Credited' if mode == 'add' else 'Debited'} <b>{fmt_curr(amt)}</b> {'to' if mode == 'add' else 'from'} <code>{uid_int}</code>\n"
        f"💰 <b>New Balance:</b> <b>{fmt_curr(nb)}</b>",
        parse_mode="HTML",
        reply_markup=KB([B("👤 View User", f"adm:uview:{uid_int}", style="primary"), B("👥 All Users", "adm:users:0", style="success")]),
    )

