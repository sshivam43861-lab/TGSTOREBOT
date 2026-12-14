import os
import certifi

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

import asyncio
import logging
from aiohttp import web
from aiogram import Bot, Dispatcher, BaseMiddleware
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery

from config import BOT_TOKEN, BOT_TITLE, ADMIN_IDS, PORT
from db import users, init_indexes, get_settings, get_force_channels, is_admin, utcnow
import notify
import qc
import lzt
import admin
import recharge
import tg
import otp
import smm
import home
from utils import esc

logging.basicConfig(level=logging.INFO)


class UserMiddleware(BaseMiddleware):
    """Ensure every user gets a wallet the first time we see them and enforce channel join."""

    async def __call__(self, handler, event, data):
        u = getattr(event, "from_user", None)
        if u and not u.is_bot:
            doc = await users.find_one({"_id": u.id}, {"username": 1})
            if doc is None:
                try:
                    await users.insert_one({
                        "_id": u.id,
                        "balance": 0.0,
                        "username": u.username,
                        "name": u.full_name,
                        "joined": utcnow(),
                    })
                    uname = f"@{esc(u.username)}" if u.username else "N/A"
                    await notify.alert_admins(
                        f"👤 <b>New User Started Bot</b>\n"
                        f"• <b>Name:</b> <a href='tg://user?id={u.id}'>{esc(u.full_name)}</a>\n"
                        f"• <b>Username:</b> {uname}\n"
                        f"• <b>ID:</b> <code>{u.id}</code>"
                    )
                except Exception:
                    pass
            elif doc.get("username") != u.username:
                await users.update_one({"_id": u.id}, {"$set": {"username": u.username, "name": u.full_name}})

            if not await is_admin(u.id) and await get_force_channels():
                if isinstance(event, CallbackQuery) and event.data == "verify_join":
                    return await handler(event, data)
                if not await home.is_member(data["bot"], u.id):
                    text, kb = await home.join_prompt()
                    if isinstance(event, CallbackQuery):
                        await event.answer("❌ Please join our channels first!", show_alert=True)
                        try:
                            await event.message.answer(text, reply_markup=kb, parse_mode="HTML")
                        except Exception:
                            pass
                    elif isinstance(event, Message):
                        await event.answer(text, reply_markup=kb, parse_mode="HTML")
                    return

        return await handler(event, data)


async def start_health_server():
    """Bind to $PORT when hosted on Railway Web Service so healthchecks succeed."""
    if not PORT:
        return None
    app = web.Application()

    async def health(_request):
        return web.json_response({"ok": True, "bot": BOT_TITLE})

    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"[bot] Health server listening on port {PORT}")
    return runner


async def main():
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(UserMiddleware())
    dp.callback_query.outer_middleware(UserMiddleware())

    # admin first so its text prompts always win
    for r in (admin.router, recharge.router, tg.router, otp.router, smm.router, home.router):
        dp.include_router(r)

    health_runner = await start_health_server()
    notify.set_bot(bot)
    await init_indexes()
    s = await get_settings()
    api_base = await qc.get_api_base()
    missing = [k for k, v in s["api_keys"].items() if not v]
    print(f"[bot] {BOT_TITLE} starting...")
    print(f"[bot] API Base: {api_base or 'NOT SET (configure QC_API_BASE or /admin)'}")
    if missing:
        print(f"[bot] API keys not set yet for: {', '.join(missing)} -> send /admin -> API Keys")
    bg = [asyncio.create_task(otp.otp_loop()), asyncio.create_task(smm.smm_loop())]
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        me = await bot.get_me()
        notify.set_bot_username(me.username)
        if me.first_name != BOT_TITLE:
            try:
                await bot.set_my_name(name=BOT_TITLE)
            except Exception as e:
                print(f"[bot] set_my_name skipped: {e}")
        print(f"[bot] @{me.username} is running. Admins: {ADMIN_IDS}")
        await dp.start_polling(bot)
    finally:
        for t in bg:
            t.cancel()
        if health_runner:
            await health_runner.cleanup()
        await qc.close_session()
        await lzt.close_session()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
