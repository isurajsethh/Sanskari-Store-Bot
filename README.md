# Sanskari Store Bot

## Files Included
- `bot.py` — Main Telegram Store Bot (User Panel + Owner Panel + Default Banner + 24/7 `/health` server)
- `fampay.py` — Amount-locked QR generator + Gmail IMAP auto-verify + 12-digit UTR re-check engine
- `banner.png` — Default `/start` banner image (automatically loaded if `START_BANNER` env is not set)
- `requirements.txt` — Python dependencies

## Render Deployment Settings
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python bot.py`

## Environment Variables (Render Dashboard)
- `BOT_TOKEN` = Your Telegram Bot Token from @BotFather
- `OWNER_ID` = `8283878643`
- `OWNER_USERNAME` = `isurajsethh`
- `FAMPAY_UPI_ID` = Your FamPay receiving UPI ID
- `FAMPAY_EMAIL` = Gmail address connected to FamPay alerts
- `GMAIL_APP_PASSWORD` = 16-character Gmail App Password
- `START_BANNER` = (Optional) Override banner image URL or Telegram file_id

## UptimeRobot Monitor
- Monitor Type: HTTP(s)
- URL: `https://<your-render-service>.onrender.com/health`
- Interval: 5 minutes
