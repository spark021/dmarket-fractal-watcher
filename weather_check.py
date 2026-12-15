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
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            if json_payload is not None:
                resp = HTTP.post(url, headers=headers, json=json_payload, timeout=timeout)
            else:
                resp = HTTP.post(url, headers=headers, data=data, timeout=timeout)
            return resp
        except requests.RequestException as err:
            if attempt == retries - 1:
                print(f"خطای شبکه در POST ({url}): {err}")
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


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
        ed_sig = _sign_ed25519(DMARKET_PRIVATE_KEY, string_to_sign.encode("utf-8"))
        if ed_sig:
            headers.update({
                "X-Api-Key": DMARKET_PUBLIC_KEY,
                "X-Sign-Date": timestamp,
                "X-Request-Sign": f"dmar ed25519 {ed_sig}",
            })
            return headers

        try:
            key_bytes = bytes.fromhex(DMARKET_PRIVATE_KEY)
        except ValueError:
            key_bytes = DMARKET_PRIVATE_KEY.encode("utf-8")

        signature = hmac.new(
            key_bytes,
            string_to_sign.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        headers.update({
            "X-Api-Key": DMARKET_PUBLIC_KEY,
            "X-Sign-Date": timestamp,
            "X-Request-Sign": f"dmar {signature}",
        })
    elif DMARKET_PUBLIC_KEY:
        headers["X-Api-Key"] = DMARKET_PUBLIC_KEY

    return headers


def cents_to_usd(raw_val: object) -> float | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, dict):
        raw_val = (
            raw_val.get("Amount")
            or raw_val.get("amount")
            or raw_val.get("USD")
            or raw_val.get("usd")
            or raw_val.get("value")
        )
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
        if val <= 0:
            return None
        return round(val / 100.0, 2)
    except (ValueError, TypeError):
        return None


def parse_offer_price_usd(obj: dict) -> float | None:
    if obj.get("priceCents") is not None:
        try:
            c = float(obj["priceCents"])
            if c > 0:
                return round(c / 100.0, 2)
        except (ValueError, TypeError):
            pass

    raw_price = obj.get("price")
    if isinstance(raw_price, dict):
        val = raw_price.get("USD") or raw_price.get("amount") or raw_price.get("Amount")
        if val is not None:
            try:
                f = float(val)
                if f > 0:
                    return round(f / 100.0 if f > 5000 else f, 2)
            except (ValueError, TypeError):
                pass
    elif raw_price is not None:
        try:
            f = float(raw_price)
            if f > 0:
                return round(f / 100.0 if f > 5000 else f, 2)
        except (ValueError, TypeError):
            pass
    return None


def is_trade_locked(obj: dict) -> bool:
    attrs = obj.get("attributes") if isinstance(obj.get("attributes"), dict) else {}
    extra = obj.get("extra") if isinstance(obj.get("extra"), dict) else {}
    dota2 = obj.get("dota2") if isinstance(obj.get("dota2"), dict) else {}

    for container in (attrs, extra, dota2, obj):
        if "tradable" in container and isinstance(container["tradable"], bool):
            return not container["tradable"]
        if "isTradable" in container and isinstance(container["isTradable"], bool):
            return not container["isTradable"]

    for container in (attrs, extra, dota2, obj):
        for k in ("tradeLockDuration", "tradeLock", "tradeLockDays"):
            if k in container and container[k] is not None:
                v = container[k]
                if isinstance(v, (int, float)) and v > 0:
                    return True
                if isinstance(v, str) and v.strip() not in ("", "0", "0s", "null", "None", "false", "False"):
                    return True

    return False


def fetch_lowest_sell_prices(title: str) -> tuple[float | None, float | None]:
    min_locked: float | None = None
    min_unlocked: float | None = None

    decoded_v2 = (
        f"/marketplace-api/v2/offers"
        f"?gameId={GAME_ID}"
        f"&title={title}"
        f"&orderBy=price"
        f"&orderDir=asc"
        f"&limit=100"
    )
    encoded_v2 = (
        f"{DMARKET_API_URL}/marketplace-api/v2/offers"
        f"?gameId={GAME_ID}"
        f"&title={requests.utils.quote(title)}"
        f"&orderBy=price"
        f"&orderDir=asc"
        f"&limit=100"
    )
    try:
        resp = http_get_retry(encoded_v2, headers=sign_dmarket_request("GET", decoded_v2), timeout=20)
        if resp is not None and resp.ok:
            data = resp.json() or {}
            for obj in data.get("items") or []:
                if not isinstance(obj, dict):
                    continue
                price = parse_offer_price_usd(obj)
                if price
