import json
import os
from pathlib import Path
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
RAW_CHAT_IDS = os.getenv("CHAT_IDS", "").strip()
CHAT_IDS = [cid.strip() for cid in RAW_CHAT_IDS.split(",") if cid.strip()]

ITEM_TITLE = os.getenv("ITEM_TITLE", "Fractal Horns of Inner Abysm").strip()
EXCLUDED_GEM = os.getenv("EXCLUDED_GEM", "Reflection's Shade").strip()
STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))

ALLOWED_VARIANTS = (
    "Fractal Horns of Inner Abysm",
    "Inscribed Fractal Horns of Inner Abysm",
    "Autographed Fractal Horns of Inner Abysm",
    "Corrupted Fractal Horns of Inner Abysm",
    "Exalted Fractal Horns of Inner Abysm",
)

MARKET_URL = "https://api.dmarket.com/exchange/v1/market/items/v2"

MARKET_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/140.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://dmarket.com/",
}

MARKET_PAGE_URL = (
    "https://dmarket.com/ingame-items/item-list/dota2-skins"
    "?title=Fractal%20Horns%20of%20Inner%20Abysm&orderBy=updated&orderDir=desc"
)


def extract_items_list(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("objects", "items", "data", "result"):
            val = payload.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def fetch_items() -> tuple[list[dict], str | None, dict | list | None]:
    params = {
        "orderBy": "updated",
        "orderDir": "desc",
        "isLoggedIn": "false",
        "treeFilters": "itemSlug[]=fractal-horns-of-inner-abysm",
        "gameId": "a8db",
        "pageSize": 100,
        "side": "market",
        "currency": "USD",
        "platform": "browse",
        "pageToken": "",
    }

    try:
        resp = requests.get(
            MARKET_URL,
            params=params,
            headers=MARKET_HEADERS,
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        return extract_items_list(data), None, data
    except requests.RequestException as err:
        return [], f"خطا در دریافت لیست آیتم‌ها: {err}", None
    except ValueError as err:
        return [], f"خطا در خواندن JSON پاسخ: {err}", None


def extract_id(item: dict) -> str:
    for key in ("itemId", "id", "assetId", "classId"):
        val = item.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            return str(val).strip()
    return ""


def extract_title(item: dict) -> str:
    for key in ("title", "name"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ITEM_TITLE


def is_tracked_variant(title: str) -> bool:
    t = title.lower()
    return any(v.lower() in t for v in ALLOWED_VARIANTS)


def extract_price_value(item: dict) -> float | None:
    price = item.get("price")
    if isinstance(price, dict):
        usd = price.get("USD") or price.get("usd") or price.get("amount")
        if usd is not None:
            try:
                val = float(usd)
                if val > 500:
                    val = val / 100.0
                return round(val, 2)
            except (ValueError, TypeError):
                return None
    elif isinstance(price, (int, float)):
        val = float(price)
        if val > 500:
            val = val / 100.0
        return round(val, 2)
    return None


def format_price_usd(val: float | None) -> str:
    if val is None:
        return "نامشخص"
    return f"${val:.2f}"


def _find_prismatic_in_container(obj: object) -> str | None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if "prismatic" in kl and isinstance(v, str) and v.strip():
                return v.strip()
            if (
                kl in ("paintcolor", "gemcolor", "color", "name", "title")
                and isinstance(v, str)
                and v.strip()
                and "prismatic" in str(obj).lower()
            ):
                return v.strip()
            found = _find_prismatic_in_container(v)
            if found:
                return found
    elif isinstance(obj, list):
        for elem in obj:
            found = _find_prismatic_in_container(elem)
            if found:
                return found
    return None


def extract_prismatic_gem(item: dict) -> str | None:
