from pathlib import Path
from urllib.parse import quote
import qrcode

QR_DIR = Path(__file__).with_name("generated_qr")
QR_DIR.mkdir(exist_ok=True)

def _make_qr(value, filename):
    path = QR_DIR / filename
    qrcode.make(value).save(path)
    return str(path)

def generate_payment_qr(transaction_id, base_url):
    # The local URL is a convenience for local testing; it only opens on the same computer/network setup.
    url = f"{base_url}/?receipt={quote(str(transaction_id))}"
    path = _make_qr(url, f"payment_{transaction_id}.png")
    return path, url

def generate_product_qr(product_id, base_url):
    url = f"{base_url}/?product={quote(str(product_id))}"
    path = _make_qr(url, f"product_{product_id}.png")
    return path, url
