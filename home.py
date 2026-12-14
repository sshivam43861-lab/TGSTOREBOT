import os
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, FSInputFile
from config import BOT_TITLE, SUPPORT_LINK
from db import users, orders, get_force_channels, is_admin, get_panels
from utils import B, KB, esc, fmt_curr, edit, SEP, normalize_support

router = Router()
_LOGO_PATH = os.path.join(os.path.dirname(__file__), "assets", "logo.jpg")
_LOGO_FILE_ID = None


def _support_label(link):
    s = (link or "").strip()
    if s.startswith(("https://t.me/", "http://t.me/")):
        return "@" + s.split("t.me/", 1)[1].strip("/")
    if s.startswith("@"):
        return s
    return s


def _public_handle(url):
    u = str(url or "").strip()
    if "t.me/" in u and "+" not in u and "/joinchat/" not in u:
        part = u.split("t.me/", 1)[1].strip("/").split("?")[0]
        if part and not part.startswith("+"):
            return "@" + part
    return None


async def is_member(bot, uid):
    """Check if user has joined all Force Join channels. Gracefully skips if bot lacks access."""
    if await is_admin(uid):
        return True
    fcs = await get_force_channels()
    if not fcs:
        return True
    for ch in fcs:
        cid = ch.get("chat_id")
        if cid is None:
            continue
        try:
            m = await bot.get_chat_member(cid, uid)
            if m.status in ("left", "kicked"):
                return False
        except Exception as e:
            handle = _public_handle(ch.get("url"))
            if handle and str(cid) != handle:
                try:
                    m = await bot.get_chat_member(handle, uid)
                    if m.status in ("left", "kicked"):
                        return False
                    continue
                except Exception:
                    pass
            print(f"[force_join] check skipped for {cid}: {e}")
    return True


async def join_prompt():
    fcs = await get_force_channels()
    rows = []
    for idx, ch in enumerate(fcs, start=1):
        url = (ch.get("url") or "").strip()
        if not url:
            handle = str(ch.get("chat_id") or "")
            if handle.startswith("@"):
                url = "https://t.me/" + handle[1:]
        if url:
            label = ch.get("title") or f"Channel {idx}"
            rows.append([B(f"📢 Join {label[:24]}", url=url, style="primary")])
    rows.append([B("✅ Verify Joined", "verify_join", style="success")])
    text = (
        f"🔐 <b>{esc(BOT_TITLE)} — Channel Verification</b>\n"
        f"{SEP}\n"
        "<blockquote>Please join our official channels below to unlock all bot services, "
        "then tap <b>Verify Joined</b>.</blockquote>"
    )
    return text, KB(*rows)


async def home_view(uid, full_name, username=None):
    u = await users.find_one({"_id": uid}) or {}
    uname_val = username if username is not None else u.get("username")
    uname = f"@{esc(uname_val)}" if uname_val else "N/A"
    mention = f"<a href='tg://user?id={uid}'>{esc(full_name or u.get('name') or 'User')}</a>"
    sup = normalize_support(SUPPORT_LINK)
    sup_txt = _support_label(SUPPORT_LINK)

    text = (
        f"🤖 <b>{esc(BOT_TITLE)}</b>\n"
        f"👋 <b>Main Menu</b>\n"
        f"{SEP}\n"
        f"👤 <b>User:</b> {mention} ({uname})\n"
        f"💰 <b>INR Balance:</b> {fmt_curr(u.get('balance', 0))}\n"
        + (f"👨‍💻 <b>Support:</b> {esc(sup_txt)}\n" if sup_txt else "")
        + f"{SEP}"
    )

    rows = [
        [B("🛒 Buy Telegram Account", "buy", style="success")],
        [
            B("💳 Deposit Money (UPI)", "recharge", style="success"),
            B("⚡ All Apps & SMM", "more_services", style="primary"),
        ],
    ]
    row3 = [B("👤 Profile", "stats", style="primary")]
    if sup:
        row3.append(B("👨‍💻 Support", url=sup, style="primary"))
    else:
        row3.append(B("📜 Order History", "history", style="primary"))
    rows.append(row3)

    if await is_admin(uid):
        rows.append([B("⚙️ Admin Panel", "adm:home", style="danger")])
    return text, KB(*rows)


async def _send_home(target, uid, full_name, username=None):
    global _LOGO_FILE_ID
    text, kb = await home_view(uid, full_name, username)
    msg = target.message if isinstance(target, CallbackQuery) else target
    if os.path.isfile(_LOGO_PATH):
        try:
            if isinstance(target, CallbackQuery):
                try:
                    await msg.delete()
                except Exception:
                    pass
            photo = _LOGO_FILE_ID or FSInputFile(_LOGO_PATH)
            sent = await msg.answer_photo(photo, caption=text, reply_markup=kb, parse_mode="HTML")
            if getattr(sent, "photo", None):
                _LOGO_FILE_ID = sent.photo[-1].file_id
            return sent
        except Exception:
            _LOGO_FILE_ID = None
    if isinstance(target, CallbackQuery):
        return await edit(target, text, kb)
    return await msg.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("start"))
async def start(msg: Message, state: FSMContext):
    await state.clear()
    if not await is_member(msg.bot, msg.from_user.id):
        text, kb = await join_prompt()
        return await msg.answer(text, reply_markup=kb, parse_mode="HTML")
    await _send_home(msg, msg.from_user.id, msg.from_user.full_name, msg.from_user.username)


@router.callback_query(F.data == "verify_join")
async def verify_join(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not await is_member(cq.bot, cq.from_user.id):
        return await cq.answer("❌ Please join all channels first, then tap Verify Joined!", show_alert=True)
    await cq.answer("✅ Verified!")
    await _send_home(cq, cq.from_user.id, cq.from_user.full_name, cq.from_user.username)


@router.callback_query(F.data == "back_main")
async def back_main(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    await cq.answer()
    await _send_home(cq, cq.from_user.id, cq.from_user.full_name, cq.from_user.username)


@router.callback_query(F.data == "more_services")
async def more_services(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    text = (
        f"⚡ <b>{esc(BOT_TITLE)} — More Services</b>\n"
        f"{SEP}\n"
        "<blockquote>Select a service below:</blockquote>"
    )
    rows = [
        [B("💬 Buy WhatsApp Account", "wp_terms", style="success")],
        [B("🔥 All Apps OTP Panel", "s3_user_root", style="primary")],
        [B("🚀 Social Media (SMM)", "feature_smm_external", style="primary")],
    ]
    for p in await get_panels():
        if p.get("active", True) and p.get("kind") == "smm_v2":
            rows.append([B(f"🌐 {p['name'][:28]}", f"cp:{p['id']}:0", style="primary")])
    rows.append([B("📜 Order History", "history", style="success")])
    rows.append([B("⬅️ Back to Main Menu", "back_main", style="primary")])
    kb = KB(*rows)
    await edit(cq, text, kb)
    await cq.answer()


@router.callback_query(F.data == "stats")
async def profile(cq: CallbackQuery):
    u = await users.find_one({"_id": cq.from_user.id}) or {}
    uname = f"@{esc(cq.from_user.username)}" if cq.from_user.username else "N/A"
    sup = normalize_support(SUPPORT_LINK)
    sup_txt = _support_label(SUPPORT_LINK)
    text = (
        f"🤖 <b>{esc(BOT_TITLE)} · Profile</b>\n"
        f"{SEP}\n"
        f"<blockquote><b>👤 Name:</b> {esc(cq.from_user.full_name or 'User')}\n"
        f"<b>🆔 User ID:</b> <code>{cq.from_user.id}</code>\n"
        f"<b>🎯 Username:</b> {uname}\n"
        f"<b>💰 INR Balance:</b> {fmt_curr(u.get('balance', 0))}"
        + (f"\n<b>👨‍💻 Support:</b> {esc(sup_txt)}" if sup_txt else "")
        + "</blockquote>\n"
    )
    rows = [
        [B("📜 Order History", "history", style="success"), B("💳 Deposit (UPI)", "recharge", style="success")],
    ]
    if sup:
        rows.append([B("👨‍💻 Contact Support", url=sup, style="primary")])
    rows.append([B("⬅️ Back to Main Menu", "back_main", style="primary")])
    await edit(cq, text, KB(*rows))
    await cq.answer()


@router.callback_query(F.data == "history")
async def history(cq: CallbackQuery):
    rows = await orders.find({"user_id": cq.from_user.id}).sort("date", -1).limit(15).to_list(15)
    if not rows:
        return await cq.answer("❌ No orders found yet.", show_alert=True)
    icon = {"tg": "✈️", "wa": "💬", "otp": "📲", "smm": "🌍"}
    lines = []
    for o in rows:
        d = o.get("date")
        extra = f" · <code>{esc(o['number'])}</code>" if o.get("number") else ""
        lines.append(
            f"{icon.get(o.get('type'), '🧾')} <b>{esc(o.get('title', 'Order'))}</b>{extra}\n"
            f"     {fmt_curr(o.get('price', 0))} · {d.strftime('%d %b %H:%M') if d else ''}"
        )
    kb_rows = []
    for o in rows:
        if o.get("type") == "tg":
            if o.get("lsz_item_id") and o.get("_id"):
                kb_rows.append([B(f"📩 Get OTP · {o.get('number', '')}", f"lsz:otp:{o['_id']}", style="success")])
            elif o.get("session") and o.get("_id"):
                kb_rows.append([B(f"📩 Get OTP · {o.get('number', '')}", f"tg:otp:{o['_id']}", style="success")])
            elif o.get("api_order_id"):
                kb_rows.append([B(f"📩 Get OTP · {o.get('number', '')}", f"s2:otp:{o['api_order_id']}", style="success")])
    kb_rows.append([B("👤 Profile", "stats", style="primary"), B("🏠 Main Menu", "back_main", style="primary")])
    await edit(
        cq,
        f"📜 <b>Your last {len(rows)} orders</b>\n{SEP}\n" + "\n".join(lines),
        KB(*kb_rows),
    )
    await cq.answer()
