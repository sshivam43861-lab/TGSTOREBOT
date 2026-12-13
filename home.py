from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from config import BOT_TITLE, SUPPORT_LINK, CHECK_CHANNELS, JOIN_URLS, ADMIN_IDS
from db import users, orders
from utils import B, KB, esc, fmt_curr, edit, SEP, normalize_support

router = Router()


async def is_member(bot, uid):
    """Check if user has joined all CHECK_CHANNELS. Gracefully skips if bot lacks access."""
    if not CHECK_CHANNELS or uid in ADMIN_IDS:
        return True
    for cid in CHECK_CHANNELS:
        try:
            m = await bot.get_chat_member(cid, uid)
            if m.status in ("left", "kicked"):
                return False
        except Exception as e:
            print(f"[force_join] check skipped for {cid}: {e}")
    return True


def join_prompt():
    rows = []
    for idx, url in enumerate(JOIN_URLS, start=1):
        rows.append([B(f"📢 Join Channel {idx}", url=url, style="primary")])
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
    text = (
        f"🤖 <b>{esc(BOT_TITLE)}</b>\n\n"
        f"👥 <b>Name:</b> {mention}\n"
        f"🆔 <b>User ID:</b> <code>{uid}</code>\n"
        f"🎯 <b>Username:</b> {uname}\n"
        f"💳 <b>Balance:</b> {fmt_curr(u.get('balance', 0))}\n"
        f"{SEP}"
    )
    rows = [
        [B("📱 Buy Telegram", "buy"), B("💬 Buy WhatsApp", "wp_terms")],
        [B("⚡ All Apps OTP Panel", "s3_user_root", style="success")],
        [B("🚀 SMM-Panel", "feature_smm_external")],
        [B("📜 Order History", "history", style="success")],
        [B("💸 Recharge", "recharge"), B("👤 Profile", "stats")],
    ]
    bottom = []
    sup = normalize_support(SUPPORT_LINK)
    if sup:
        bottom.append(B("💬 Support", url=sup))
    if uid in ADMIN_IDS:
        bottom.append(B("⚙️ Settings", "adm:home", style="danger"))
    if bottom:
        rows.append(bottom)
    return text, KB(*rows)


@router.message(Command("start"))
async def start(msg: Message, state: FSMContext):
    await state.clear()
    if not await is_member(msg.bot, msg.from_user.id):
        text, kb = join_prompt()
        return await msg.answer(text, reply_markup=kb, parse_mode="HTML")
    text, kb = await home_view(msg.from_user.id, msg.from_user.full_name, msg.from_user.username)
    await msg.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "verify_join")
async def verify_join(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    if not await is_member(cq.bot, cq.from_user.id):
        return await cq.answer("❌ Please join all channels first, then tap Verify Joined!", show_alert=True)
    await cq.answer("✅ Verified!")
    text, kb = await home_view(cq.from_user.id, cq.from_user.full_name, cq.from_user.username)
    await edit(cq, text, kb)


@router.callback_query(F.data == "back_main")
async def back_main(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await home_view(cq.from_user.id, cq.from_user.full_name, cq.from_user.username)
    await edit(cq, text, kb)
    await cq.answer()


@router.callback_query(F.data == "stats")
async def profile(cq: CallbackQuery):
    u = await users.find_one({"_id": cq.from_user.id}) or {}
    uname = f"@{esc(cq.from_user.username)}" if cq.from_user.username else "N/A"
    text = (
        f"🤖 <b>{esc(BOT_TITLE)} · Profile</b>\n"
        f"{SEP}\n"
        f"<blockquote><b>👥 Name:</b> {esc(cq.from_user.full_name or 'User')}\n"
        f"<b>🆔 User ID:</b> <code>{cq.from_user.id}</code>\n"
        f"<b>🎯 Username:</b> {uname}\n"
        f"<b>💳 Balance:</b> {fmt_curr(u.get('balance', 0))}</blockquote>\n"
    )
    await edit(cq, text, KB([B("📜 History", "history")], [B("⬅️ Back", "back_main")]))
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
    await edit(
        cq,
        f"📜 <b>Your last {len(rows)} orders</b>\n{SEP}\n" + "\n".join(lines),
        KB([B("👤 Profile", "stats"), B("🏠 Home", "back_main")]),
    )
    await cq.answer()
