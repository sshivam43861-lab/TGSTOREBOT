"""Wallet recharge: Auto UPI (QR code generation) and Manual UPI (admin approval)."""

import asyncio
import re
import urllib.parse
from io import BytesIO
from urllib.parse import quote

from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, BufferedInputFile, URLInputFile

from config import BOT_TITLE, SUPPORT_LINK
from db import get_settings, get_admins, is_admin, txns, users, utcnow
import payments
from payments import MIN_AUTO_UPI, MAX_AUTO_UPI, VERIFY_ATTEMPTS, VERIFY_GAP
from notify import get_bot, log_event
from utils import B, KB, esc, fmt_curr, edit, normalize_support, SEP

router = Router()


class RC(StatesGroup):
    auto_amount = State()
    auto_utr = State()
    claim_shot = State()
    manual_amount = State()
    manual_shot = State()


async def _replace(cq, text=None, kb=None, photo=None):
    msg = cq.message
    try:
        if photo:
            await msg.delete()
            return await msg.answer_photo(
                photo,
                caption=text,
                reply_markup=kb,
                parse_mode="HTML"
            )
        return await msg.edit_text(
            text,
            reply_markup=kb,
            parse_mode="HTML"
        )
    except Exception:
        try:
            await msg.delete()
        except Exception:
            pass

        if photo:
            return await msg.answer_photo(
                photo,
                caption=text,
                reply_markup=kb,
                parse_mode="HTML"
            )

        return await msg.answer(
            text,
            reply_markup=kb,
            parse_mode="HTML"
        )


def parse_amount(text):
    try:
        a = float(
            str(text or "")
            .strip()
            .replace("₹", "")
            .replace(",", "")
        )
        return round(a, 2) if a > 0 else None
    except Exception:
        return None


@router.callback_query(F.data == "recharge")
async def recharge_menu(cq: CallbackQuery, state: FSMContext):
    await state.clear()

    s = await get_settings()
    upi_id = (
        s.get("AUTO_UPI_ID")
        or s.get("MANUAL_UPI_ID")
        or "sihagchoudhary1@fam"
    )

    text = (
        f"💳 <b>Deposit Funds via UPI QR</b>\n{SEP}\n"
        f"• UPI ID: <code>{esc(upi_id)}</code>\n\n"
        "<i>Send the amount you want to deposit "
        "(e.g. <code>100</code>, <code>500</code>):</i>"
    )

    await state.set_state(RC.auto_amount)

    await _replace(
        cq,
        text,
        KB([B("❌ Cancel", "back_main", style="danger")])
    )


@router.message(StateFilter(RC.auto_amount), F.text, ~F.text.startswith("/"))
async def auto_amount(msg: Message, state: FSMContext):
    amt = parse_amount(msg.text)

    if amt is None or amt <= 0 or amt > 1000000:
        return await msg.answer("❌ Enter a valid amount (e.g. 100).")

    await state.update_data(amount=amt)

    s = await get_settings()
    upi_id = (
        s.get("AUTO_UPI_ID")
        or s.get("MANUAL_UPI_ID")
        or "sihagchoudhary1@fam"
    )
    title = str(s.get("BOT_TITLE") or "TGSTORE")

    upi_uri = (
        f"upi://pay?pa={upi_id}"
        f"&pn={urllib.parse.quote(title)}"
        f"&am={amt:.2f}&cu=INR"
    )

    qr_url = (
        "https://api.qrserver.com/v1/create-qr-code/"
        f"?size=320x320&data={urllib.parse.quote(upi_uri)}"
    )

    text = (
        f"💳 <b>Scan &amp; Pay via UPI QR</b>\n{SEP}\n"
        f"• <b>Amount:</b> <b>{fmt_curr(amt)}</b>\n"
        f"• <b>UPI ID:</b> <code>{esc(upi_id)}</code>\n\n"
        "<i>1. Scan the QR code with GPay, PhonePe, or Paytm.\n"
        f"2. Pay exactly <b>{fmt_curr(amt)}</b>.\n"
        "3. After payment, click <b>I Have Paid</b> "
        "to enter UTR or send a screenshot.</i>"
    )

    kb = KB(
        [
            B("✅ I Have Paid (Enter UTR)", "rc:utr"),
            B("📸 Send Screenshot", "rc:already")
        ],
        [
            B("⬅️ Cancel", "recharge", style="primary")
        ],
    )

    try:
        await msg.answer_photo(
            URLInputFile(qr_url),
            caption=text,
            parse_mode="HTML",
            reply_markup=kb
        )
    except Exception:
        await msg.answer(
            f"{text}\n\nUPI Link: <code>{esc(upi_uri)}</code>",
            parse_mode="HTML",
            reply_markup=kb
        )


@router.callback_query(F.data == "rc:utr")
async def utr_prompt(cq: CallbackQuery, state: FSMContext):
    await state.set_state(RC.auto_utr)

    await _replace(
        cq,
        "💬 <b>Send your UTR / UPI Reference Number</b> (12 digits):",
        KB([B("❌ Cancel", "recharge", style="danger")])
    )


@router.message(StateFilter(RC.auto_utr), F.text, ~F.text.startswith("/"))
async def auto_utr(msg: Message, state: FSMContext):
    data = await state.get_data()
    amt = data.get("amount")

    if not amt:
        await state.clear()
        return await msg.answer(
            "⌛ Session expired. Start the recharge again."
        )

    utr = payments.clean_id(msg.text)

    if not utr or len(utr) < 6:
        return await msg.answer(
            "❌ Invalid UTR. Send the 12-digit transaction reference number."
        )

    dup = await txns.find_one({
        "utr": utr,
        "status": "approved"
    })

    if dup:
        return await msg.answer("❌ This UTR has already been used.")

    wait = await msg.answer(
        "⏳ <i>Verifying payment with bank... Please wait 10s</i>",
        parse_mode="HTML"
    )

    status = "notfound"
    res = None

    for attempt in range(VERIFY_ATTEMPTS):
        status, res = await payments.utr_lookup(utr, amt)

        if status == "found":
            r, bal = await payments.auto_upi_credit(
                msg.from_user.id,
                msg.from_user.username,
                msg.from_user.full_name,
                amt,
                utr,
                res or {}
            )

            if r == "ok":
                await state.clear()

                await log_event(
                    f"💳 <b>Auto UPI Deposit</b>\n"
                    f"• <b>User:</b> {esc(msg.from_user.full_name)} "
                    f"(<code>{msg.from_user.id}</code>)\n"
                    f"• <b>Amount:</b> {fmt_curr(amt)}\n"
                    f"• <b>UTR:</b> <code>{esc(utr)}</code>"
                )

                return await edit(
                    wait,
                    f"✅ <b>Payment received!</b>\n{SEP}\n"
                    f"<b>Added:</b> {fmt_curr(amt)}\n"
                    f"<b>New balance:</b> {fmt_curr(bal)}",
                    KB([
                        B("🏠 Main Menu", "back_main", style="primary")
                    ])
                )

            if r == "claimed":
                await state.clear()

                return await edit(
                    wait,
                    "❌ <b>This payment was already credited.</b>",
                    KB([
                        B("⬅️ Back", "recharge", style="primary")
                    ])
                )

            return await edit(
                wait,
                "⚠️ <b>Something went wrong while crediting.</b>",
                KB([
                    B("⬅️ Back", "recharge", style="primary")
                ])
            )

        if status == "error":
            break

        if attempt < VERIFY_ATTEMPTS - 1:
            await asyncio.sleep(VERIFY_GAP)

    await state.update_data(utr=utr)

    msg_text = (
        "⚠️ <b>UTR API error right now.</b>\n"
        "<i>Try again in a bit, or send a screenshot for manual approval.</i>"
        if status == "error"
        else
        "❌ <b>Payment not found yet.</b>\n"
        "<i>Bank updates can take a minute. Try again, or send a screenshot.</i>"
    )

    await edit(
        wait,
        msg_text,
        KB([
            B("📸 Send Screenshot", "rc:already"),
            B("⬅️ Back", "recharge", style="primary")
        ])
    )


@router.callback_query(F.data == "rc:already")
async def already_paid(cq: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    if not data.get("amount"):
        return await cq.answer(
            "⌛ Session expired. Start the recharge again.",
            show_alert=True
        )

    await cq.answer()
    await state.set_state(RC.claim_shot)

    await _replace(
        cq,
        "📸 <b>Send a screenshot of your payment</b> "
        "(showing the UTR and amount).\n"
        "<i>An admin will verify it.</i>",
        KB([B("❌ Cancel", "recharge", style="danger")])
    )


@router.message(StateFilter(RC.claim_shot, RC.manual_shot), F.photo)
async def claim_shot(msg: Message, state: FSMContext):
    data = await state.get_data()
    amt = data.get("amount")

    if not amt:
        await state.clear()
        return await msg.answer(
            "⌛ Session expired. Start the recharge again."
        )

    photo = msg.photo[-1].file_id
    utr = payments.clean_id(data.get("utr"))

    res = await txns.insert_one({
        "user_id": msg.from_user.id,
        "username": msg.from_user.username,
        "full_name": msg.from_user.full_name,
        "amount": float(amt),
        "method": "auto_upi_claim",
        "utr": utr or None,
        "screenshot": photo,
        "status": "pending",
        "created_at": utcnow(),
    })

    await state.clear()

    tid = str(res.inserted_id)

    cap = (
        f"💳 <b>New UPI payment claim</b>\n{SEP}\n"
        f"<b>User:</b> {esc(msg.from_user.full_name)} "
        f"(<code>{msg.from_user.id}</code>)\n"
        f"<b>Amount:</b> {fmt_curr(amt)}\n"
        + (
            f"<b>UTR:</b> <code>{esc(utr)}</code>\n"
            if utr else ""
        )
    )

    kb = KB([
        B("✅ Approve", f"rc:ok:{tid}", style="success"),
        B("❌ Decline", f"rc:no:{tid}", style="danger")
    ])

    for a in await get_admins():
        try:
            await get_bot().send_photo(
                a,
                photo,
                caption=cap,
                parse_mode="HTML",
                reply_markup=kb
            )
        except Exception:
            pass

    await msg.answer(
        "✅ <b>Request submitted.</b>\n"
        "An admin will verify your payment shortly.",
        parse_mode="HTML",
        reply_markup=KB([
            B("🏠 Main Menu", "back_main", style="primary")
        ])
    )


@router.callback_query(
    F.data.startswith("rc:ok:") | F.data.startswith("rc:no:")
)
async def decide(cq: CallbackQuery):
    if not await is_admin(cq.from_user.id):
        return await cq.answer("Not allowed.", show_alert=True)

    _, action, tid = cq.data.split(":", 2)
    bot = get_bot()

    if action == "ok":
        st, txn = await payments.approve_txn(
            tid,
            cq.from_user.id
        )

        if st == "ok":
            await cq.answer("Approved")

            try:
                await cq.message.edit_caption(
                    caption=(
                        (cq.message.caption or "")
                        + f"\n\n✅ <b>Approved</b> by {cq.from_user.id}"
                    ),
                    parse_mode="HTML",
                    reply_markup=None
                )
            except Exception:
                pass

            u = await users.find_one({
                "_id": txn["user_id"]
            }) or {}

            await log_event(
                f"✅ <b>Deposit Approved</b>\n"
                f"• <b>User ID:</b> <code>{txn['user_id']}</code>\n"
                f"• <b>Amount:</b> {fmt_curr(txn['amount'])}"
            )

            try:
                await bot.send_message(
                    txn["user_id"],
                    f"✅ <b>Payment approved!</b>\n"
                    f"{fmt_curr(txn['amount'])} added.",
                    parse_mode="HTML"
                )
            except Exception:
                pass

        else:
            await cq.answer(
                "Already handled.",
                show_alert=True
            )

        return

    txn = await payments.decline_txn(
        tid,
        cq.from_user.id
    )

    if not txn:
        return await cq.answer(
            "Already handled.",
            show_alert=True
        )

    await cq.answer("Declined")

    try:
        await cq.message.edit_caption(
            caption=(
                (cq.message.caption or "")
                + f"\n\n❌ <b>Declined</b> by {cq.from_user.id}"
            ),
            parse_mode="HTML",
            reply_markup=None
        )
    except Exception:
        pass

    try:
        await bot.send_message(
            txn["user_id"],
            f"❌ <b>Your payment of {fmt_curr(txn['amount'])} "
            f"was declined.</b>",
            parse_mode="HTML"
        )
    except Exception:
        pass
