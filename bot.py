import os
import json
import time
import asyncio
import logging
import secrets
import string
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Dict, Any, List, Optional

from aiohttp import web
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from fampay import FamPayGatewayEngine

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("SanskariStore")

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BANNER_PATH = os.path.join(BASE_DIR, "banner.png")

DATA_FILE = os.getenv("DATA_FILE", "/tmp/sanskari_store_data.json")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8283878643"))
CONTACT_BOT_USERNAME = os.getenv("CONTACT_BOT_USERNAME", "Sanskari_DM_Bot").lstrip("@")
OWNER_USERNAME = os.getenv("OWNER_USERNAME", CONTACT_BOT_USERNAME).lstrip("@")
START_BANNER = os.getenv("START_BANNER", "").strip()
PORT = int(os.getenv("PORT", "8080"))

gateway = FamPayGatewayEngine()


def ist_now_str() -> str:
    now = datetime.now(IST)
    return f"{now.strftime('%d-%m-%Y')}, {now.strftime('%A')}, {now.strftime('%I:%M:%S %p IST')}"


def default_db() -> Dict[str, Any]:
    return {
        "storage_channel": None,
        "maintenance_mode": False,
        "admins": [],
        "users": {},
        "products": {},
        "redeem_codes": {},
        "revoked_codes": [],
    }


def load_db() -> Dict[str, Any]:
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                base = default_db()
                base.update(data)
                return base
        except Exception:
            pass
    return default_db()


def save_db(db: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(DATA_FILE) or ".", exist_ok=True)
    tmp_path = f"{DATA_FILE}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, DATA_FILE)


DB = load_db()


def is_owner(uid: int) -> bool:
    return int(uid) == int(OWNER_ID)


def is_admin_or_owner(uid: int) -> bool:
    return int(uid) == int(OWNER_ID) or int(uid) in DB.get("admins", [])


def ensure_user(tg_user) -> Dict[str, Any]:
    uid_str = str(tg_user.id)
    full_name = (tg_user.full_name or "User").strip()
    uname = f"@{tg_user.username}" if tg_user.username else "None"
    if uid_str not in DB["users"]:
        DB["users"][uid_str] = {
            "id": tg_user.id,
            "name": full_name,
            "username": uname,
            "balance": 0,
            "given_products": [],
            "qr_purchases": [],
            "all_purchases": [],
        }
        save_db(DB)
    else:
        DB["users"][uid_str]["name"] = full_name
        DB["users"][uid_str]["username"] = uname
    return DB["users"][uid_str]


def build_grid_2x2(
    buttons: List[InlineKeyboardButton],
    page: int = 0,
    per_page: int = 4,
    prefix: str = "pg",
) -> List[List[InlineKeyboardButton]]:
    total = len(buttons)
    if total == 0:
        return []
    max_page = max(0, (total - 1) // per_page)
    page = max(0, min(page, max_page))
    chunk = buttons[page * per_page : (page + 1) * per_page]
    rows = [chunk[i : i + 2] for i in range(0, len(chunk), 2)]
    if max_page > 0:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"{prefix}_prev:{page - 1}"))
        if page < max_page:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"{prefix}_next:{page + 1}"))
        if nav:
            rows.append(nav)
    return rows


def user_start_keyboard() -> InlineKeyboardMarkup:
    contact_target = CONTACT_BOT_USERNAME or OWNER_USERNAME or "Sanskari_DM_Bot"
    grid = [
        [
            InlineKeyboardButton("📋 Services List", callback_data="u_list:0"),
            InlineKeyboardButton("➕ Add Money", callback_data="u_add"),
        ],
        [
            InlineKeyboardButton("📊 My Status", callback_data="u_status"),
            InlineKeyboardButton("🛍️ Purchased", callback_data="u_purchased"),
        ],
        [
            InlineKeyboardButton("👤 Contact Owner", url=f"https://t.me/{contact_target}"),
        ],
    ]
    return InlineKeyboardMarkup(grid)


def add_money_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔳 By QR", callback_data="add_by_qr"),
                InlineKeyboardButton("🎟 Redeem Code", callback_data="add_by_code"),
            ]
        ]
    )


def owner_panel_keyboard() -> InlineKeyboardMarkup:
    grid = [
        [
            InlineKeyboardButton("➕ Add Product", callback_data="o_add_prod"),
            InlineKeyboardButton("🗑 Remove Product", callback_data="o_rm_prod:0"),
        ],
        [
            InlineKeyboardButton("✏️ Replace & Edit Product", callback_data="o_edit_prod:0"),
            InlineKeyboardButton("🎟 Generate Redeem Code", callback_data="o_gen_code"),
        ],
        [
            InlineKeyboardButton("🚫 Revoke Redeem Code", callback_data="o_rev_code"),
            InlineKeyboardButton("📢 Broadcast", callback_data="o_bcast"),
        ],
        [
            InlineKeyboardButton("🛠 Maintenance Mode", callback_data="o_maint"),
            InlineKeyboardButton("👑 Add Admin", callback_data="o_add_adm"),
        ],
        [
            InlineKeyboardButton("❌ Remove Admin", callback_data="o_rm_adm"),
            InlineKeyboardButton("👥 Users", callback_data="o_users"),
        ],
        [
            InlineKeyboardButton("📥 Add Storage Channel", callback_data="o_add_ch"),
            InlineKeyboardButton("📤 Delete Storage Channel", callback_data="o_del_ch"),
        ],
    ]
    return InlineKeyboardMarkup(grid)


async def schedule_auto_delete(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_id: int, delay: int = 120):
    await asyncio.sleep(delay)
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass


async def deliver_product_to_user(
    context: ContextTypes.DEFAULT_TYPE,
    target_chat_id: int,
    user_record: Dict[str, Any],
    product: Dict[str, Any],
    source_label: str,
    price_paid: int,
    send_owner_alert: bool = True,
):
    notice = "\n\n⚠️ Security reason ki wajah se yeh 2 minute mein delete ho jayega."
    prefix = "🎁 Owner ne aapko yeh product diya hai.\n\n" if source_label == "Owner Give" else ""
    caption_text = f"{prefix}📦 *{product['name']}*{notice}"

    sent_msg = None
    m_type = product.get("material_type", "text")
    m_val = product.get("material_value", "")
    f_id = product.get("file_id")

    if f_id and m_type == "document":
        sent_msg = await context.bot.send_document(
            chat_id=target_chat_id,
            document=f_id,
            caption=caption_text,
            parse_mode="Markdown",
            protect_content=True,
        )
    elif f_id and m_type == "photo":
        sent_msg = await context.bot.send_photo(
            chat_id=target_chat_id,
            photo=f_id,
            caption=caption_text,
            parse_mode="Markdown",
            protect_content=True,
        )
    elif f_id and m_type == "video":
        sent_msg = await context.bot.send_video(
            chat_id=target_chat_id,
            video=f_id,
            caption=caption_text,
            parse_mode="Markdown",
            protect_content=True,
        )
    else:
        sent_msg = await context.bot.send_message(
            chat_id=target_chat_id,
            text=f"{prefix}📦 *{product['name']}*\n\n{m_val}{notice}",
            parse_mode="Markdown",
            protect_content=True,
        )

    if sent_msg:
        context.application.create_task(schedule_auto_delete(context, target_chat_id, sent_msg.message_id, 120))

    stamp = ist_now_str()
    entry = {
        "product_id": product["id"],
        "product_name": product["name"],
        "price": price_paid,
        "method": source_label,
        "when": stamp,
    }
    user_record["all_purchases"].append(entry)
    if source_label == "Direct QR":
        user_record["qr_purchases"].append(entry)
    if source_label == "Owner Give":
        if product["id"] not in user_record["given_products"]:
            user_record["given_products"].append(product["id"])
    save_db(DB)

    if send_owner_alert and source_label != "Owner Give":
        alert_txt = (
            "🛒 *New Product Purchased!*\n\n"
            f"• *Name:* {user_record['name']}\n"
            f"• *Username:* {user_record['username']}\n"
            f"• *Numerical ID:* `{user_record['id']}`\n"
            f"• *Product:* {product['name']}\n"
            f"• *Price:* ₹{price_paid}\n"
            f"• *Method:* {source_label}\n"
            f"• *Date / Day / Time:* {stamp}"
        )
        try:
            await context.bot.send_message(chat_id=OWNER_ID, text=alert_txt, parse_mode="Markdown")
        except Exception:
            pass


async def send_locked_qr_flow(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    amount: int,
    purpose: str,
    product_id: Optional[str] = None,
):
    order, qr_path = gateway.generate_locked_qr(
        user_id=user_id,
        amount=amount,
        purpose=purpose,
        product_id=product_id,
    )
    context.user_data["active_order_id"] = order.order_id

    try:
        with open(qr_path, "rb") as photo_file:
            await context.bot.send_photo(
                chat_id=chat_id,
                photo=photo_file,
                caption=f"🔒 *Lock QR Code Generated*\nAmount: *₹{amount}*\nQR scan karke payment karein.",
                parse_mode="Markdown",
            )
    finally:
        gateway.cleanup_order_qr(order.order_id)

    verified, _status = gateway.auto_verify_order(order.order_id)
    if verified:
        await complete_paid_order(context, chat_id, order.order_id, via="Auto-Verify")
        return

    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("UTR Daalein", callback_data=f"utr_btn:{order.order_id}")]]
    )
    await context.bot.send_message(
        chat_id=chat_id,
        text="⏳ Auto-verify abhi confirm nahi hua hai. Payment ke baad neeche *UTR Daalein* par click karein:",
        parse_mode="Markdown",
        reply_markup=kb,
    )


async def complete_paid_order(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    order_id: str,
    via: str = "Auto-Verify",
):
    order = gateway.orders.get(order_id)
    if not order:
        return
    u_rec = DB["users"].get(str(order.user_id))
    if not u_rec:
        return

    if order.purpose == "wallet_add":
        u_rec["balance"] = int(u_rec.get("balance", 0)) + int(order.amount)
        save_db(DB)
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"✅ ₹{order.amount} aapke wallet mein add ho gaya hai! Current Balance: *₹{u_rec['balance']}*",
            parse_mode="Markdown",
        )
    elif order.purpose == "direct_product" and order.product_id:
        prod = DB["products"].get(order.product_id)
        if prod:
            method = "Direct QR" if via != "Wallet" else "Wallet"
            await deliver_product_to_user(
                context=context,
                target_chat_id=chat_id,
                user_record=u_rec,
                product=prod,
                source_label=method,
                price_paid=int(order.amount),
                send_owner_alert=True,
            )


def format_status_text(u_rec: Dict[str, Any]) -> str:
    return (
        "📊 *Aapka Status*\n\n"
        f"• *Name:* {u_rec['name']}\n"
        f"• *ID:* `{u_rec['id']}`\n"
        f"• *Wallet Balance:* ₹{u_rec['balance']}\n"
        f"• *Total Purchased:* {len(u_rec['all_purchases'])}"
    )


def format_purchased_text(u_rec: Dict[str, Any]) -> str:
    items = u_rec.get("all_purchases", [])
    if not items:
        return "🛍️ Aapne abhi tak koi product purchase nahi kiya hai."
    lines = ["🛍️ *Aapke Purchased Products:*\n"]
    for idx, it in enumerate(items, 1):
        lines.append(f"{idx}. *{it['product_name']}* — ₹{it['price']} ({it['method']}) | {it['when']}")
    return "\n".join(lines)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    ensure_user(user)
    context.user_data.clear()

    if is_owner(user.id):
        await update.message.reply_text(
            "👑 *Sanskari Store — Owner Panel*",
            parse_mode="Markdown",
            reply_markup=owner_panel_keyboard(),
        )
        return

    if DB.get("maintenance_mode") and not is_admin_or_owner(user.id):
        await update.message.reply_text("🛠 Store abhi maintenance mode mein hai. Kripya thodi der baad try karein.")
        return

    welcome_text = (
        "✨ *Sanskari Store* mein aapka swagat hai!\n\n"
        "• Uplabdh services ki list dekhne ya purchase karne ke liye /list command ka upyog karein.\n"
        "• Wallet mein paise add karne ke liye /addmoney command ka upyog karein.\n"
        "• Apna status dekhne ke liye /status command ka upyog karein.\n"
        "• Kharide gaye services ki list dekhne ke liye /purchased command ka upyog karein.\n\n"
        "Ya neeche diye gaye buttons par click karein:"
    )

    if START_BANNER:
        await update.message.reply_photo(
            photo=START_BANNER,
            caption=welcome_text,
            parse_mode="Markdown",
            reply_markup=user_start_keyboard(),
        )
    elif os.path.exists(DEFAULT_BANNER_PATH):
        with open(DEFAULT_BANNER_PATH, "rb") as banner_file:
            await update.message.reply_photo(
                photo=banner_file,
                caption=welcome_text,
                parse_mode="Markdown",
                reply_markup=user_start_keyboard(),
            )
    else:
        await update.message.reply_text(
            welcome_text,
            parse_mode="Markdown",
            reply_markup=user_start_keyboard(),
        )


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    ensure_user(user)
    if DB.get("maintenance_mode") and not is_admin_or_owner(user.id):
        await update.message.reply_text("🛠 Store abhi maintenance mode mein hai.")
        return
    await show_products_grid(update, context, page=0, edit=False)


async def cmd_addmoney(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    ensure_user(user)
    if DB.get("maintenance_mode") and not is_admin_or_owner(user.id):
        await update.message.reply_text("🛠 Store abhi maintenance mode mein hai.")
        return
    await update.message.reply_text(
        "💳 *Wallet Mein Paise Add Karein:*",
        parse_mode="Markdown",
        reply_markup=add_money_keyboard(),
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    u_rec = ensure_user(user)
    await update.message.reply_text(format_status_text(u_rec), parse_mode="Markdown")


async def cmd_purchased(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    u_rec = ensure_user(user)
    await update.message.reply_text(format_purchased_text(u_rec), parse_mode="Markdown")


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message or not is_owner(user.id):
        return
    context.user_data["owner_flow"] = {"step": "add_prod_name"}
    await update.message.reply_text("➕ *Add Product*\n\nKripya *Product Name* bhejein:", parse_mode="Markdown")


async def show_products_grid(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0, edit: bool = False):
    prods = list(DB["products"].values())
    if not prods:
        msg = "📭 Abhi koi product available nahi hai."
        if edit and update.callback_query:
            await update.callback_query.edit_message_text(msg)
        elif update.message:
            await update.message.reply_text(msg)
        return

    btns = [
        InlineKeyboardButton(f"{p['name']} (₹{p['price']})", callback_data=f"buy_prod:{p['id']}")
        for p in prods
    ]
    rows = build_grid_2x2(btns, page=page, per_page=4, prefix="ul")
    markup = InlineKeyboardMarkup(rows)
    text = "🛍️ *Uplabdh Products / Services* (2x2 Grid):"
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, parse_mode="Markdown", reply_markup=markup)
    elif update.message:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=markup)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.from_user:
        return
    # Answer callback immediately so buttons always feel instant
    try:
        await query.answer()
    except Exception:
        pass

    user = query.from_user
    u_rec = ensure_user(user)
    data = query.data or ""

    if data.startswith("ul_prev:") or data.startswith("ul_next:"):
        pg = int(data.split(":")[1])
        await show_products_grid(update, context, page=pg, edit=True)
        return

    if data.startswith("u_list:"):
        pg = int(data.split(":")[1])
        await show_products_grid(update, context, page=pg, edit=True)
        return

    if data == "u_add":
        if query.message:
            await query.message.reply_text(
                "💳 *Wallet Mein Paise Add Karein:*",
                parse_mode="Markdown",
                reply_markup=add_money_keyboard(),
            )
        return

    if data == "add_by_qr":
        context.user_data["user_await"] = "qr_amount"
        if query.message:
            await query.message.reply_text("Aap apne khate me kitna amount add karna chahte hai")
        return

    if data == "add_by_code":
        context.user_data["user_await"] = "redeem_code"
        if query.message:
            await query.message.reply_text("Redeem code dale")
        return

    if data == "u_status":
        if query.message:
            await query.message.reply_text(format_status_text(u_rec), parse_mode="Markdown")
        return

    if data == "u_purchased":
        if query.message:
            await query.message.reply_text(format_purchased_text(u_rec), parse_mode="Markdown")
        return

    if data.startswith("buy_prod:"):
        pid = data.split(":")[1]
        prod = DB["products"].get(pid)
        if not prod:
            if query.message:
                await query.message.reply_text("❌ Product nahi mila.")
            return

        chat_id = query.message.chat_id if query.message else user.id
        price = int(prod["price"])
        bal = int(u_rec.get("balance", 0))
        if bal >= price:
            u_rec["balance"] = bal - price
            save_db(DB)
            await deliver_product_to_user(
                context=context,
                target_chat_id=chat_id,
                user_record=u_rec,
                product=prod,
                source_label="Wallet",
                price_paid=price,
                send_owner_alert=True,
            )
        else:
            await send_locked_qr_flow(
                context=context,
                chat_id=chat_id,
                user_id=user.id,
                amount=price,
                purpose="direct_product",
                product_id=pid,
            )
        return

    if data.startswith("utr_btn:"):
        order_id = data.split(":")[1]
        context.user_data["awaiting_utr_order_id"] = order_id
        if query.message:
            await query.message.reply_text("Apna 12 anko ka UTR dale")
        return

    if data.startswith("utr_ok:") or data.startswith("utr_no:"):
        if not is_owner(user.id):
            return
        action, order_id = data.split(":")
        if action == "utr_ok":
            ok, order = gateway.approve_order_utr(order_id)
            if ok and order:
                await complete_paid_order(context, order.user_id, order.order_id, via="Owner Approved UTR")
                if query.message:
                    await query.message.reply_text(f"✅ Order `{order_id}` approved.", parse_mode="Markdown")
        else:
            if query.message:
                await query.message.reply_text(f"❌ Order `{order_id}` rejected.", parse_mode="Markdown")
        return

    if not is_owner(user.id):
        return

    if data == "o_add_prod":
        context.user_data["owner_flow"] = {"step": "add_prod_name"}
        if query.message:
            await query.message.reply_text("➕ *Add Product*\n\nProduct Name bhejein:", parse_mode="Markdown")
        return

    if data == "o_confirm_add_prod":
        draft = context.user_data.get("prod_draft")
        if not draft:
            return
        pid = f"P{int(time.time())}{secrets.token_hex(2).upper()}"
        prod = {
            "id": pid,
            "name": draft["name"],
            "price": draft["price"],
            "material_type": draft["material_type"],
            "material_value": draft["material_value"],
            "file_id": draft.get("file_id"),
        }
        DB["products"][pid] = prod
        save_db(DB)
        context.user_data.pop("prod_draft", None)
        if query.message:
            await query.message.reply_text(
                "New product add kiya gaya\n"
                f"Product Name: {prod['name']}\n"
                f"Material: {prod['material_value']}\n"
                f"Price: ₹{prod['price']}"
            )
        return

    if data.startswith("o_rm_prod:"):
        pg = int(data.split(":")[1])
        btns = [
            InlineKeyboardButton(f"🗑 {p['name']}", callback_data=f"o_do_rm:{p['id']}")
            for p in DB["products"].values()
        ]
        if not btns:
            if query.message:
                await query.message.reply_text("Koi product nahi hai.")
            return
        if query.message:
            await query.message.reply_text(
                "Hatane ke liye product chunein:",
                reply_markup=InlineKeyboardMarkup(build_grid_2x2(btns, page=pg, per_page=4, prefix="orm")),
            )
        return

    if data.startswith("o_do_rm:"):
        pid = data.split(":")[1]
        removed = DB["products"].pop(pid, None)
        save_db(DB)
        if query.message:
            await query.message.reply_text(f"✅ Product '{removed['name'] if removed else pid}' hata diya gaya.")
        return

    if data.startswith("o_edit_prod:"):
        pg = int(data.split(":")[1])
        btns = [
            InlineKeyboardButton(f"✏️ {p['name']}", callback_data=f"o_pick_edit:{p['id']}")
            for p in DB["products"].values()
        ]
        if not btns:
            if query.message:
                await query.message.reply_text("Edit karne ke liye koi product nahi hai.")
            return
        if query.message:
            await query.message.reply_text(
                "Edit karne ke liye product chunein:",
                reply_markup=InlineKeyboardMarkup(build_grid_2x2(btns, page=pg, per_page=4, prefix="oed")),
            )
        return

    if data.startswith("o_pick_edit:"):
        pid = data.split(":")[1]
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Name", callback_data=f"o_ef:{pid}:name"),
                    InlineKeyboardButton("Price", callback_data=f"o_ef:{pid}:price"),
                ],
                [
                    InlineKeyboardButton("Material", callback_data=f"o_ef:{pid}:material"),
                ],
            ]
        )
        if query.message:
            await query.message.reply_text("Kya edit/replace karna hai?", reply_markup=kb)
        return

    if data.startswith("o_ef:"):
        _, pid, field_name = data.split(":")
        context.user_data["owner_flow"] = {"step": "edit_val", "pid": pid, "field": field_name}
        if query.message:
            await query.message.reply_text(f"Naya *{field_name}* bhejein:", parse_mode="Markdown")
        return

    if data == "o_gen_code":
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("🎲 Auto Code", callback_data="o_code_auto"),
                    InlineKeyboardButton("✍️ Custom Code", callback_data="o_code_custom"),
                ]
            ]
        )
        if query.message:
            await query.message.reply_text("Redeem code type chunein:", reply_markup=kb)
        return

    if data == "o_code_auto":
        alphabet = string.ascii_letters + string.digits
        code = "".join(secrets.choice(alphabet) for _ in range(9))
        context.user_data["owner_flow"] = {"step": "code_amt", "code": code}
        if query.message:
            await query.message.reply_text(f"Auto Code generated: `{code}`\nAb *Amount (₹)* bhejein:", parse_mode="Markdown")
        return

    if data == "o_code_custom":
        context.user_data["owner_flow"] = {"step": "code_custom_str"}
        if query.message:
            await query.message.reply_text("Apna *Custom Redeem Code* bhejein:", parse_mode="Markdown")
        return

    if data == "o_rev_code":
        context.user_data["owner_flow"] = {"step": "revoke_code"}
        if query.message:
            await query.message.reply_text("Jis redeem code ko revoke karna hai woh code bhejein:")
        return

    if data == "o_bcast":
        context.user_data["owner_flow"] = {"step": "broadcast"}
        if query.message:
            await query.message.reply_text("Sabhi users ko bhejne ke liye message bhejein:")
        return

    if data == "o_maint":
        DB["maintenance_mode"] = not bool(DB.get("maintenance_mode"))
        save_db(DB)
        state = "ON" if DB["maintenance_mode"] else "OFF"
        if query.message:
            await query.message.reply_text(f"🛠 Maintenance Mode ab *{state}* hai.", parse_mode="Markdown")
        return

    if data == "o_add_adm":
        context.user_data["owner_flow"] = {"step": "add_admin"}
        if query.message:
            await query.message.reply_text("Naye Admin ki *Numerical User ID* bhejein:", parse_mode="Markdown")
        return

    if data == "o_rm_adm":
        context.user_data["owner_flow"] = {"step": "rm_admin"}
        if query.message:
            await query.message.reply_text("Hatane wale Admin ki *Numerical User ID* bhejein:", parse_mode="Markdown")
        return

    if data == "o_add_ch":
        context.user_data["owner_flow"] = {"step": "add_channel"}
        if query.message:
            await query.message.reply_text("Storage Channel ki *Numerical ID* (jaise `-1001234567890`) bhejein:", parse_mode="Markdown")
        return

    if data == "o_del_ch":
        DB["storage_channel"] = None
        save_db(DB)
        if query.message:
            await query.message.reply_text("📤 Storage Channel hata diya gaya hai. Ab naya add kar sakte hain.")
        return

    if data == "o_users":
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("👤 Normal User", callback_data="u_cat_norm:0"),
                    InlineKeyboardButton("💎 Premium User", callback_data="u_cat_prem:0"),
                ],
                [
                    InlineKeyboardButton("🚀 Ultra User", callback_data="u_cat_ultra:0"),
                ],
            ]
        )
        if query.message:
            await query.message.reply_text("👥 User category chunein:", reply_markup=kb)
        return

    if data.startswith("u_cat_norm:"):
        pg = int(data.split(":")[1])
        all_u = list(DB["users"].values())
        btns = [
            InlineKeyboardButton(u["name"][:18], callback_data=f"u_det_norm:{u['id']}")
            for u in all_u
        ]
        rows = build_grid_2x2(btns, page=pg, per_page=10, prefix="unorm")
        rows.append([InlineKeyboardButton("🎁 Give Service", callback_data="o_give_pick_u:0")])
        if query.message:
            await query.message.reply_text(
                f"👤 *Normal Users* (Page {pg + 1}):",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(rows),
            )
        return

    if data.startswith("u_det_norm:"):
        uid_str = data.split(":")[1]
        u = DB["users"].get(uid_str)
        if not u:
            return
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🗑 Remove Given Service", callback_data=f"o_rev_given:{uid_str}")]]
        )
        if query.message:
            await query.message.reply_text(
                f"👤 *User Detail*\n• *Name:* {u['name']}\n• *Username:* {u['username']}\n• *Numerical ID:* `{u['id']}`",
                parse_mode="Markdown",
                reply_markup=kb,
            )
        return

    if data.startswith("o_rev_given:"):
        uid_str = data.split(":")[1]
        u = DB["users"].get(uid_str)
        if u:
            u["given_products"] = []
            u["all_purchases"] = [x for x in u.get("all_purchases", []) if x.get("method") != "Owner Give"]
            save_db(DB)
        if query.message:
            await query.message.reply_text("✅ Diya gaya service hata diya gaya; user ab Normal User mein hai.")
        return

    if data.startswith("o_give_pick_u:"):
        pg = int(data.split(":")[1])
        btns = [
            InlineKeyboardButton(u["name"][:18], callback_data=f"o_give_u:{u['id']}:0")
            for u in DB["users"].values()
        ]
        if query.message:
            await query.message.reply_text(
                "Kis Normal User ko free service deni hai?",
                reply_markup=InlineKeyboardMarkup(build_grid_2x2(btns, page=pg, per_page=10, prefix="ogpu")),
            )
        return

    if data.startswith("o_give_u:"):
        _, target_uid, ppg = data.split(":")
        btns = [
            InlineKeyboardButton(p["name"][:18], callback_data=f"o_do_give:{target_uid}:{p['id']}")
            for p in DB["products"].values()
        ]
        if query.message:
            await query.message.reply_text(
                "Kaunsa product free mein dena hai?",
                reply_markup=InlineKeyboardMarkup(build_grid_2x2(btns, page=int(ppg), per_page=10, prefix="ogu")),
            )
        return

    if data.startswith("o_do_give:"):
        _, target_uid, pid = data.split(":")
        u = DB["users"].get(target_uid)
        prod = DB["products"].get(pid)
        if u and prod:
            await deliver_product_to_user(
                context=context,
                target_chat_id=int(target_uid),
                user_record=u,
                product=prod,
                source_label="Owner Give",
                price_paid=0,
                send_owner_alert=False,
            )
            if query.message:
                await query.message.reply_text(f"✅ '{prod['name']}' free mein {u['name']} ko bhej diya gaya.")
        return

    if data.startswith("u_cat_prem:"):
        pg = int(data.split(":")[1])
        prem_users = [u for u in DB["users"].values() if u.get("qr_purchases")]
        btns = [
            InlineKeyboardButton(u["name"][:18], callback_data=f"u_det_prem:{u['id']}")
            for u in prem_users
        ]
        if query.message:
            await query.message.reply_text(
                f"💎 *Premium Users (Direct QR Buyers)* (Page {pg + 1}):",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(build_grid_2x2(btns, page=pg, per_page=10, prefix="uprem")),
            )
        return

    if data.startswith("u_det_prem:"):
        uid_str = data.split(":")[1]
        u = DB["users"].get(uid_str)
        if not u:
            return
        last_qr = u.get("qr_purchases", [])[-1] if u.get("qr_purchases") else {}
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🚫 Remove From Premium", callback_data=f"o_rm_prem:{uid_str}")]]
        )
        if query.message:
            await query.message.reply_text(
                "💎 *Premium User Detail*\n"
                f"• *Name:* {u['name']}\n"
                f"• *Username:* {u['username']}\n"
                f"• *Numerical ID:* `{u['id']}`\n"
                f"• *Product:* {last_qr.get('product_name', '-')}\n"
                f"• *Price:* ₹{last_qr.get('price', 0)}\n"
                f"• *Date/Time/Day:* {last_qr.get('when', '-')}",
                parse_mode="Markdown",
                reply_markup=kb,
            )
        return

    if data.startswith("o_rm_prem:"):
        uid_str = data.split(":")[1]
        u = DB["users"].get(uid_str)
        if u:
            u["qr_purchases"] = []
            u["all_purchases"] = [x for x in u.get("all_purchases", []) if x.get("method") != "Direct QR"]
            save_db(DB)
        if query.message:
            await query.message.reply_text("✅ User ko Premium User se hata diya gaya hai.")
        return

    if data.startswith("u_cat_ultra:"):
        pg = int(data.split(":")[1])
        ultra_users = [u for u in DB["users"].values() if int(u.get("balance", 0)) > 0 or u.get("all_purchases")]
        btns = [
            InlineKeyboardButton(u["name"][:18], callback_data=f"u_det_ultra:{u['id']}")
            for u in ultra_users
        ]
        if query.message:
            await query.message.reply_text(
                f"🚀 *Ultra Users* (Page {pg + 1}):",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(build_grid_2x2(btns, page=pg, per_page=10, prefix="uultra")),
            )
        return

    if data.startswith("u_det_ultra:"):
        uid_str = data.split(":")[1]
        u = DB["users"].get(uid_str)
        if not u:
            return
        purchases = u.get("all_purchases", [])
        p_lines = [
            f"  {i}. {p['product_name']} — ₹{p['price']} ({p['method']}) | {p['when']}"
            for i, p in enumerate(purchases, 1)
        ] or ["  Koi product buy nahi kiya."]
        if query.message:
            await query.message.reply_text(
                "🚀 *Ultra User Detail*\n"
                f"• *Name:* {u['name']}\n"
                f"• *Username:* {u['username']}\n"
                f"• *Numerical ID:* `{u['id']}`\n"
                f"• *Balance:* ₹{u['balance']}\n"
                f"• *Total Bought:* {len(purchases)}\n"
                "• *Purchases:*\n" + "\n".join(p_lines),
                parse_mode="Markdown",
            )
        return


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    msg = update.message
    if not user or not msg:
        return
    u_rec = ensure_user(user)
    text = (msg.text or "").strip()

    utr_order_id = context.user_data.get("awaiting_utr_order_id")
    if utr_order_id and text:
        context.user_data.pop("awaiting_utr_order_id", None)
        ok, status = gateway.recheck_utr(utr_order_id, text)
        if status == "invalid_utr":
            await msg.reply_text("⚠️ Kripya sahi *12 anko ka UTR* dalein.", parse_mode="Markdown")
            return
        if status == "duplicate_utr":
            await msg.reply_text("⚠️ Yeh UTR pehle hi use ho chuka hai.")
            return
        if ok:
            await complete_paid_order(context, msg.chat_id, utr_order_id, via="UTR Re-Check")
            return

        order = gateway.orders.get(utr_order_id)
        if order:
            kb = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("✅ Approve", callback_data=f"utr_ok:{utr_order_id}"),
                        InlineKeyboardButton("❌ Reject", callback_data=f"utr_no:{utr_order_id}"),
                    ]
                ]
            )
            try:
                await context.bot.send_message(
                    chat_id=OWNER_ID,
                    text=(
                        "🔍 *UTR Re-Check Pending Approval*\n"
                        f"• *User:* {u_rec['name']} (`{user.id}`)\n"
                        f"• *Amount:* ₹{order.amount}\n"
                        f"• *UTR:* `{text}`\n"
                        f"• *Time:* {ist_now_str()}"
                    ),
                    parse_mode="Markdown",
                    reply_markup=kb,
                )
            except Exception:
                pass
        await msg.reply_text("🔄 UTR receive ho gaya aur dobara check kiya ja raha hai.")
        return

    user_await = context.user_data.get("user_await")
    if user_await == "qr_amount" and text:
        if not text.isdigit() or int(text) <= 0:
            await msg.reply_text("⚠️ Kripya sahi amount (numbers mein) likhein.")
            return
        context.user_data.pop("user_await", None)
        await send_locked_qr_flow(
            context=context,
            chat_id=msg.chat_id,
            user_id=user.id,
            amount=int(text),
            purpose="wallet_add",
        )
        return

    if user_await == "redeem_code" and text:
        context.user_data.pop("user_await", None)
        code_obj = DB["redeem_codes"].get(text)
        if not code_obj or text in DB.get("revoked_codes", []):
            await msg.reply_text("❌ Invalid ya revoke kiya gaya redeem code.")
            return
        if time.time() > code_obj["expires_at"]:
            await msg.reply_text("⏰ Yeh redeem code expire ho chuka hai.")
            return
        uid_str = str(user.id)
        if uid_str in code_obj["used_by"]:
            await msg.reply_text("⚠️ Aap apni is ID se yeh redeem code pehle hi use kar chuke hain.")
            return
        if len(code_obj["used_by"]) >= code_obj["max_users"]:
            await msg.reply_text("⚠️ Is redeem code ki maximum user limit poori ho chuki hai.")
            return

        code_obj["used_by"].append(uid_str)
        u_rec["balance"] = int(u_rec.get("balance", 0)) + int(code_obj["amount"])
        save_db(DB)
        await msg.reply_text(
            f"✅ Redeem code successful! *₹{code_obj['amount']}* aapke wallet mein add ho gaya.\n"
            f"Naya Balance: *₹{u_rec['balance']}*",
            parse_mode="Markdown",
        )
        return

    if is_owner(user.id) and "owner_flow" in context.user_data:
        flow = context.user_data["owner_flow"]
        step = flow.get("step")

        if step == "add_prod_name" and text:
            context.user_data["prod_draft"] = {"name": text}
            flow["step"] = "add_prod_material"
            await msg.reply_text("Ab *Material* (file, photo, video, text, link, ya bot username) bhejein:", parse_mode="Markdown")
            return

        if step == "add_prod_material":
            draft = context.user_data.get("prod_draft", {})
            if msg.document:
                draft["material_type"] = "document"
                draft["file_id"] = msg.document.file_id
                draft["material_value"] = msg.document.file_name or "Document File"
            elif msg.photo:
                draft["material_type"] = "photo"
                draft["file_id"] = msg.photo[-1].file_id
                draft["material_value"] = "Photo Media"
            elif msg.video:
                draft["material_type"] = "video"
                draft["file_id"] = msg.video.file_id
                draft["material_value"] = "Video Media"
            else:
                draft["material_type"] = "text"
                draft["material_value"] = text or "Material"
            context.user_data["prod_draft"] = draft
            flow["step"] = "add_prod_price"
            await msg.reply_text("Ab *Price (₹)* numbers mein bhejein:", parse_mode="Markdown")
            return

        if step == "add_prod_price" and text:
            if not text.isdigit() or int(text) < 0:
                await msg.reply_text("⚠️ Sahi price (number) dalein.")
                return
            draft = context.user_data.get("prod_draft", {})
            draft["price"] = int(text)
            context.user_data["prod_draft"] = draft
            context.user_data.pop("owner_flow", None)
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Add Products", callback_data="o_confirm_add_prod")]])
            await msg.reply_text(
                f"Confirm karein:\n• Name: *{draft.get('name')}*\n• Material: *{draft.get('material_value')}*\n• Price: *₹{draft.get('price')}*",
                parse_mode="Markdown",
                reply_markup=kb,
            )
            return

        if step == "edit_val" and text:
            pid = flow["pid"]
            fld = flow["field"]
            prod = DB["products"].get(pid)
            context.user_data.pop("owner_flow", None)
            if prod:
                if fld == "name":
                    prod["name"] = text
                elif fld == "price" and text.isdigit():
                    prod["price"] = int(text)
                elif fld == "material":
                    prod["material_type"] = "text"
                    prod["material_value"] = text
                    prod["file_id"] = None
                save_db(DB)
                await msg.reply_text("✅ Product update ho gaya.")
            return

        if step == "code_custom_str" and text:
            flow["code"] = text
            flow["step"] = "code_amt"
            await msg.reply_text("Ab *Amount (₹)* bhejein:", parse_mode="Markdown")
            return

        if step == "code_amt" and text.isdigit():
            flow["amount"] = int(text)
            flow["step"] = "code_days"
            await msg.reply_text("Kitne *din (days)* tak valid rahega? (number bhejein):", parse_mode="Markdown")
            return

        if step == "code_days" and text.isdigit():
            flow["days"] = int(text)
            flow["step"] = "code_max"
            await msg.reply_text("Total *kitne users* claim kar sakte hain? (number bhejein):", parse_mode="Markdown")
            return

        if step == "code_max" and text.isdigit():
            max_u = int(text)
            code = flow["code"]
            amt = flow["amount"]
            days = flow["days"]
            DB["redeem_codes"][code] = {
                "code": code,
                "amount": amt,
                "expires_at": time.time() + (days * 86400),
                "max_users": max_u,
                "used_by": [],
            }
            save_db(DB)
            context.user_data.pop("owner_flow", None)
            await msg.reply_text(
                f"🎟 *Redeem Code Created*\n• Code: `{code}`\n• Amount: ₹{amt}\n• Days: {days}\n• Max Users: {max_u} (1 user = 1 use)",
                parse_mode="Markdown",
            )
            return

        if step == "revoke_code" and text:
            if text not in DB["revoked_codes"]:
                DB["revoked_codes"].append(text)
                save_db(DB)
            context.user_data.pop("owner_flow", None)
            await msg.reply_text(f"🚫 Code `{text}` revoke kar diya gaya hai.", parse_mode="Markdown")
            return

        if step == "broadcast" and text:
            context.user_data.pop("owner_flow", None)
            sent_cnt = 0
            for uid_str in DB["users"].keys():
                try:
                    await context.bot.send_message(chat_id=int(uid_str), text=text)
                    sent_cnt += 1
                except Exception:
                    pass
            await msg.reply_text(f"📢 Broadcast {sent_cnt} users ko bhej diya gaya.")
            return

        if step == "add_admin" and text.isdigit():
            aid = int(text)
            if aid not in DB["admins"]:
                DB["admins"].append(aid)
                save_db(DB)
            context.user_data.pop("owner_flow", None)
            await msg.reply_text(f"👑 Admin `{aid}` add ho gaya.", parse_mode="Markdown")
            return

        if step == "rm_admin" and text.isdigit():
            aid = int(text)
            if aid in DB["admins"]:
                DB["admins"].remove(aid)
                save_db(DB)
            context.user_data.pop("owner_flow", None)
            await msg.reply_text(f"❌ Admin `{aid}` hat gaya.", parse_mode="Markdown")
            return

        if step == "add_channel" and text:
            DB["storage_channel"] = text
            save_db(DB)
            context.user_data.pop("owner_flow", None)
            await msg.reply_text(f"📥 Storage Channel `{text}` set ho gaya.", parse_mode="Markdown")
            return


async def run_health_and_bot():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable missing hai.")

    app_web = web.Application()

    async def health(_request):
        return web.Response(text="OK - Sanskari Store Running")

    app_web.router.add_get("/", health)
    app_web.router.add_get("/health", health)

    runner = web.AppRunner(app_web)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"Health server running on port {PORT}")

    tg_app = ApplicationBuilder().token(BOT_TOKEN).build()
    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("list", cmd_list))
    tg_app.add_handler(CommandHandler("addmoney", cmd_addmoney))
    tg_app.add_handler(CommandHandler("status", cmd_status))
    tg_app.add_handler(CommandHandler("purchased", cmd_purchased))
    tg_app.add_handler(CommandHandler("add", cmd_add))
    tg_app.add_handler(CallbackQueryHandler(on_callback))
    tg_app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, on_message))

    await tg_app.initialize()
    await tg_app.start()
    await tg_app.updater.start_polling(drop_pending_updates=True)

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()
        await runner.cleanup()


def main():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(run_health_and_bot())
    finally:
        loop.close()


if __name__ == "__main__":
    main()
