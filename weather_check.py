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

WEATHER_OFFSET_FILE = Path("weather_tg_offset.txt")
WEATHER_LAST_UPD_FILE = Path("weather_last_update_id.txt")
MAX_CMD_AGE_SEC = 1800
FEE_RATE = 0.05  # ۵ درصد کارمزد فروش در DMarket

WEATHER_ITEMS = [
    "Genuine Weather Rain",
    "Genuine Weather Ash",
    "Genuine Weather Moonbeam",
    "Genuine Weather Spring",
    "Genuine Weather Harvest",
    "Genuine Weather Sirocco",
    "Genuine Weather Pestilence",
    "Genuine Weather Aurora",
    "Genuine Weather Snow",
]

HTTP = requests.Session()


def http_get_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict | None = None,
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            resp = HTTP.get(url, headers=headers, params=params, timeout=timeout)
            return resp
        except requests.RequestException as err:
            if attempt == retries - 1:
                print(f"خطای شبکه در GET ({url}): {err}")
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def http_post_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    data: str | None = None,
    json_payload: dict | None = None,
    
