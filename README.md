# Sanskari Store Bot (v3)

## Files Included
- `bot.py` — Main Telegram Store Bot (User Panel + Owner Panel + `/addmoney` + `/status` + `/list` + `/purchased` + `/start` + `/add` + Contact Owner DM Bot link + 24/7 `/health` server)
- `fampay.py` — Amount-locked QR generator + Gmail IMAP auto-verify + 12-digit UTR re-check engine
- `banner.png` — Default `/start` banner image
- `requirements.txt` — Python dependencies

## BotFather Commands (/setcommands)
```text
start - Store open karein
list - Products aur services dekhein
addmoney - Wallet mein paise add karein
status - Apna status aur balance dekhein
purchased - Kharide gaye products dekhein
```

## Render Environment Variables
- `BOT_TOKEN` = Your Telegram Bot Token from @BotFather
- `OWNER_ID` = `8283878643`
- `CONTACT_BOT_USERNAME` = `Sanskari_DM_Bot`
- `FAMPAY_UPI_ID` = Your FamPay receiving UPI ID
- `FAMPAY_EMAIL` = Gmail address connected to FamPay alerts
- `GMAIL_APP_PASSWORD` = 16-character Gmail App Password
- `START_BANNER` = (Optional) Override banner image URL or Telegram file_id
