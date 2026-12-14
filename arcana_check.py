import hashlib
import hmac
import html
import json
import os
from pathlib import Path
import time
import requests

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    HAS_CRYPTO = True
except Exception:
    HAS_CRYPTO = False

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
DMARKET_PUBLIC_KEY = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
DMARKET_PRIVATE_KEY = os.getenv("DMARKET_PRIVATE_KEY", "").strip()
DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")
GAME_ID = os.getenv("GAME_ID", "9a92").strip()

ARCANA_OFFSET_FILE = Path("arcana_tg_offset.txt")
ARCANA_LAST_UPD_FILE = Path("arcana_last_update_id.txt")
MAX_CMD_AGE_SEC = 7200  # ۲ ساعت برای پوشش تاخیر اجرای خودکار
FEE_RATE = 0.05  # ۵ درصد کارمزد فروش در DMarket

ARCANA_ITEMS = [
    "Fractal Horns of Inner Abysm",
    "Demon Eater",
    "Blades of Voth Domosh",
    "Swine of the Sunken Galley",
    "Tempest Helm of the Thundergod",
    "Frost Avalanche",
    "Manifold Paradox",
    "Great Sage's Reckoning",
    "Bladeform Legacy",
    "Fiery Soul of the Slayer",
    "The Magus Cypher",
    "Feast of Abscession",
    "Flockheart's Gamble",
    "Compass of the Rising Gale",
    "One True King",
    "Claszian Apostasy",
    "Crown of the Fall",
]

HTTP = requests.Session()


def _sign_ed25519(private_key_str: str, message: bytes) -> str | None:
    if not HAS_CRYPTO or not private_key_str:
        return None
    try:
        if "BEGIN" in private_key_str:
            key = serialization.load_pem_private_key(private_key_str.encode("utf-8"), password=None)
            if isinstance(key, Ed25519PrivateKey):
                return key.sign(message).hex()
        raw = bytes.fromhex(private_key_str)
        if len(raw) == 64:
            raw = raw[:32]
        if len(raw) == 32:
            key = Ed25519PrivateKey.from_private_bytes(raw)
            return key.sign(message).hex()
    except Exception:
        return None
    return None


def sign_dmarket_request(
    method: str,
    decoded_path_and_query: str,
    body: str = "",
    is_json: bool = False,
) -> dict[str, str]:
    timestamp = str(int(time.time()))
    string_to_sign = f"{method.upper()}{decoded_path_and_query}{body}{timestamp}"
    headers: dict[str, str] = {"Accept": "application/json"}
    if is_json:
        headers["Content-Type"] = "application/json"

    if DMARKET_PUBLIC_KEY and DMARKET_PRIVATE_KEY:
        ed_
