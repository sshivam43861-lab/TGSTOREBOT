# Multi-Service Telegram Reseller Bot

Services:
- Buy Telegram Account (Server 2)
- All Apps OTP Panel (Server 3)
- WhatsApp Account (Server 3)
- Social Media Services (SMM Panel)
- Auto & Manual UPI Wallet Recharge + Must-Join Channel Verification + Channel Activity Logs

## Deploy on Railway
1. Push this folder to a GitHub repository.
2. Create a new project on Railway from your GitHub repo.
3. Add a **MongoDB** database in Railway (`+ New` -> `Database` -> `MongoDB`), or set `DATABASE_URL` to your MongoDB Atlas URI. Railway's `MONGO_URL` is detected automatically.
4. Set your environment variables in Railway **Variables**:
   - `BOT_TOKEN`
   - `API_ID`
   - `API_HASH`
   - `ADMIN_ID`
   - `BOT_TITLE`
   - `SUPPORT_LINK`
   - `LOG_CHANNEL_ID` & `LOG_CHANNEL_ID_2`
   - `CHECK_CHANNELS` & `JOIN_URLS`
   - `UPI_ID`
   - `QC_API_BASE` (optional at boot; can also be set via `/admin`)
5. Make sure the bot is an **Administrator** in your `CHECK_CHANNELS` and `LOG_CHANNEL_ID` channels so Must-Join checks and logs work properly.
6. Open your bot on Telegram and send `/admin` to configure API Keys, Profit %, and Auto/Manual UPI settings.
