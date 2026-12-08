import os
import re
import time
import uuid
import imaplib
import email
from email.header import decode_header
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple, Any
import qrcode


@dataclass
class GatewayConfig:
    upi_id: str = field(default_factory=lambda: os.getenv("FAMPAY_UPI_ID", "").strip())
    email: str = field(default_factory=lambda: os.getenv("FAMPAY_EMAIL", "").strip())
    app_password: str = field(default_factory=lambda: os.getenv("GMAIL_APP_PASSWORD", "").strip())
    store_name: str = field(default_factory=lambda: os.getenv("STORE_NAME", "Sanskari Store").strip())
    imap_host: str = field(default_factory=lambda: os.getenv("IMAP_HOST", "imap.gmail.com").strip())
    imap_port: int = field(default_factory=lambda: int(os.getenv("IMAP_PORT", "993")))
    min_amount: int = 1
    qr_ttl_seconds: int = 900


@dataclass
class PaymentOrder:
    order_id: str
    user_id: int
    amount: int
    purpose: str  # "wallet_add" | "direct_product"
    product_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    status: str = "pending"  # "pending" | "paid" | "expired"
    utr: Optional[str] = None
    qr_file_path: Optional[str] = None


class FamPayGatewayEngine:
    def __init__(self, config: Optional[GatewayConfig] = None):
        self.config: GatewayConfig = config or GatewayConfig()
        self.orders: Dict[str, PaymentOrder] = {}
        self.used_utrs: set = set()

    def update_upi_id(self, new_upi_id: str) -> None:
        cleaned = (new_upi_id or "").strip()
        if cleaned:
            self.config.upi_id = cleaned

    def is_valid_utr(self, utr_text: str) -> bool:
        return bool(re.fullmatch(r"\d{12}", (utr_text or "").strip()))

    def is_utr_used(self, utr_text: str) -> bool:
        return (utr_text or "").strip() in self.used_utrs

    def mark_utr_used(self, utr_text: str) -> None:
        cleaned = (utr_text or "").strip()
        if self.is_valid_utr(cleaned):
            self.used_utrs.add(cleaned)

    def build_upi_uri(self, amount: int, order_id: str) -> str:
        upi = (self.config.upi_id or "fampay@upi").strip()
        payee = (self.config.store_name or "Sanskari Store").replace(" ", "%20")
        note = f"{self.config.store_name}-{order_id}".replace(" ", "%20")
        return f"upi://pay?pa={upi}&pn={payee}&am={int(amount)}&cu=INR&tn={note}"

    def generate_locked_qr(
        self,
        user_id: int,
        amount: int,
        purpose: str = "wallet_add",
        product_id: Optional[str] = None,
        output_dir: str = "/tmp/sanskari_qr",
    ) -> Tuple[PaymentOrder, str]:
        amt = int(amount)
        if amt < self.config.min_amount:
            raise ValueError(f"Amount kam se kam ₹{self.config.min_amount} hona chahiye.")

        order_id = f"SKR{int(time.time())}{uuid.uuid4().hex[:6].upper()}"
        os.makedirs(output_dir, exist_ok=True)
        qr_path = os.path.join(output_dir, f"{order_id}.png")

        uri = self.build_upi_uri(amt, order_id)
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=10,
            border=4,
        )
        qr.add_data(uri)
        qr.make(fit=True)

        img = qr.make_image(fill_color="#0F172A", back_color="#FFFFFF")
        img.save(qr_path)

        order = PaymentOrder(
            order_id=order_id,
            user_id=user_id,
            amount=amt,
            purpose=purpose,
            product_id=product_id,
            status="pending",
            qr_file_path=qr_path,
        )
        self.orders[order_id] = order
        return order, qr_path

    @staticmethod
    def cleanup_file(path: Optional[str]) -> None:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    def cleanup_order_qr(self, order_id: str) -> None:
        order = self.orders.get(order_id)
        if order and order.qr_file_path:
            self.cleanup_file(order.qr_file_path)
            order.qr_file_path = None

    @staticmethod
    def _decode_header(val: Optional[str]) -> str:
        if not val:
            return ""
        out = []
        for part, enc in decode_header(val):
            if isinstance(part, bytes):
                out.append(part.decode(enc or "utf-8", errors="ignore"))
            else:
                out.append(str(part))
        return "".join(out)

    def _extract_body(self, msg: Any) -> str:
        chunks = []
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                disp = str(part.get("Content-Disposition") or "")
                if ctype in ("text/plain", "text/html") and "attachment" not in disp:
                    payload = part.get_payload(decode=True)
                    if payload:
                        chunks.append(payload.decode("utf-8", errors="ignore"))
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                chunks.append(payload.decode("utf-8", errors="ignore"))
        return "\n".join(chunks)

    def _check_gmail(self, amount: int, utr: Optional[str] = None, limit: int = 15) -> bool:
        addr = (self.config.email or "").strip()
        pw = (self.config.app_password or "").replace(" ", "").strip()
        if not addr or not pw:
            return False

        try:
            mail = imaplib.IMAP4_SSL(self.config.imap_host, self.config.imap_port, timeout=10)
            mail.login(addr, pw)
            mail.select("INBOX")
            status, data = mail.search(None, "ALL")
            if status != "OK" or not data or not data[0]:
                mail.logout()
                return False

            ids = data[0].split()[-limit:]
            amt_str = str(int(amount))
            utr_clean = (utr or "").strip()

            for mid in reversed(ids):
                st, msg_data = mail.fetch(mid, "(RFC822)")
                if st != "OK" or not msg_data:
                    continue
                raw = msg_data[0][1]
                if not isinstance(raw, bytes):
                    continue
                parsed = email.message_from_bytes(raw)
                subj = self._decode_header(parsed.get("Subject"))
                text = f"{subj}\n{self._extract_body(parsed)}"

                if utr_clean and utr_clean in text:
                    mail.logout()
                    return True

                if not utr_clean:
                    low = text.lower()
                    amt_ok = (
                        f"₹{amt_str}" in text
                        or f"inr {amt_str}" in low
                        or f"rs. {amt_str}" in low
                        or f"rs {amt_str}" in low
                        or re.search(rf"\b{re.escape(amt_str)}(?:\.00)?\b", text) is not None
                    )
                    word_ok = any(w in low for w in ("received", "credited", "paid", "upi", "fampay", "payment"))
                    if amt_ok and word_ok:
                        mail.logout()
                        return True

            mail.logout()
        except Exception:
            return False

        return False

    def auto_verify_order(self, order_id: str) -> Tuple[bool, str]:
        order = self.orders.get(order_id)
        if not order:
            return False, "order_not_found"
        if order.status == "paid":
            return True, "already_paid"
        if time.time() - order.created_at > self.config.qr_ttl_seconds:
            order.status = "expired"
            self.cleanup_order_qr(order_id)
            return False, "expired"

        if self._check_gmail(order.amount, utr=None):
            order.status = "paid"
            self.cleanup_order_qr(order_id)
            return True, "auto_verified"

        return False, "auto_verify_failed"

    def recheck_utr(self, order_id: str, utr_text: str) -> Tuple[bool, str]:
        order = self.orders.get(order_id)
        if not order:
            return False, "order_not_found"

        clean_utr = (utr_text or "").strip()
        if not self.is_valid_utr(clean_utr):
            return False, "invalid_utr"
        if self.is_utr_used(clean_utr):
            return False, "duplicate_utr"

        order.utr = clean_utr
        if self._check_gmail(order.amount, utr=clean_utr):
            order.status = "paid"
            self.mark_utr_used(clean_utr)
            self.cleanup_order_qr(order_id)
            return True, "verified_by_utr"

        return False, "needs_owner_check"

    def approve_order_utr(self, order_id: str, utr_text: Optional[str] = None) -> Tuple[bool, Optional[PaymentOrder]]:
        order = self.orders.get(order_id)
        if not order:
            return False, None
        final_utr = (utr_text or order.utr or "").strip()
        if final_utr and self.is_valid_utr(final_utr):
            self.mark_utr_used(final_utr)
            order.utr = final_utr
        order.status = "paid"
        self.cleanup_order_qr(order_id)
        return True, order
