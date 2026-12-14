# NotPanel Telegram Reaction Bot

All user/admin features run inside Telegram. No website or web panel.

## Features
- NotPanel API key per user; encrypted in SQLite with Fernet.
- Verify key, check wallet balance, remove key.
- New order for public channel post links using NotPanel service #2829.
- 10–10,000 reactions; random mix or exact emoji counts (up to 11).
- Speed presets (optional drip-feed total minutes).
- Price estimate from live service rate; user confirms before purchase.
- My Orders, order status lookup.
- Admin-only stats, user list, order list, block/unblock, broadcast, pause/resume.
- No internal credits, deposits, recharge, or payment collection.

## Setup
1. Create a bot with @BotFather and copy its token.
2. Get your Telegram numeric user ID (for example using @userinfobot).
3. Create a NotPanel API key. Each end user enters their own key in the bot.
4. Generate an encryption key:
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
5. Set environment variables:
   - `BOT_TOKEN`: Telegram bot token
   - `ADMIN_IDS`: your numeric Telegram user ID (comma-separated for multiple admins)
   - `FERNET_KEY`: generated Fernet key; keep it stable or saved API keys cannot be decrypted
   - `DB_PATH`: optional, defaults to `bot_data.sqlite3`
6. Install and run:
   `pip install -r requirements.txt`
   `python main.py`

## Render deployment
- Create a **Background Worker** (not a Web Service), connect your GitHub repo.
- Build command: `pip install -r requirements.txt`
- Start command: `python main.py`
- Add the three environment variables above.
- IMPORTANT: Render Free instances may sleep/stop and their local filesystem may be ephemeral. For durable data, attach a persistent disk if available on your plan, or use a managed database and update the storage layer. Keep backups.

## GitHub security
- Never commit `.env`, bot token, NotPanel API keys, database, or Fernet key.
- `.gitignore` excludes local secrets and DB.
- Each user's NotPanel key is encrypted at rest. It is still sent to the bot in a Telegram chat when entered; users should delete that message after successful verification.
- The bot does not log API keys.

## API notes
- API calls use `POST https://notpanel.com/api/v3`.
- Service #2829 is checked in the live service catalogue for price.
- The NotPanel blog documents 10–10,000 reactions, up to 11 emoji, `reactions` mix/exact formats, and optional `drip_feed_total_minutes`.
- Cancellation is not exposed in this starter because cancel eligibility and API response rules should be tested against the live account before enabling money-moving cancel actions.
- Verify current service availability, price, allowed emojis and account requirements in your NotPanel account before launch.

## Admin commands
`/stats`, `/users`, `/orders`, `/block USER_ID`, `/unblock USER_ID`,
`/broadcast`, `/stopbot`, `/startbot`, `/botstatus`, `/cancel`

## Limitations / production checklist
- This is an initial working scaffold, not end-to-end certified against a live paid NotPanel account.
- Test first with your own account and a small permitted order.
- For robust production operation, use persistent storage and add per-user rate limiting, a dedicated audit log, and admin confirmation for broadcasts.
