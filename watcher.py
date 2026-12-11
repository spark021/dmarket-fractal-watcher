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
    for container_key in ("extra", "attributes", "gems", "sockets", "stickers"):
        if container_key in item:
            found = _find_prismatic_in_container(item.get(container_key))
            if found:
                return found

    for text_key in ("description", "title", "name"):
        val = item.get(text_key)
        if isinstance(val, str) and "prismatic" in val.lower():
            for line in val.splitlines():
                if "prismatic" in line.lower():
                    cleaned = (
                        line.replace("Prismatic Gem:", "")
                        .replace("Prismatic:", "")
                        .strip(" :-•*")
                    )
                    if cleaned:
                        return cleaned
            return "Prismatic Gem"

    return None


def load_seen_state() -> dict[str, dict]:
    if not STATE_FILE.exists():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {
                str(x): {"price": None, "prismatic_gem": None, "title": ITEM_TITLE}
                for x in data
            }
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        pass
    return {}


def save_seen_state(state: dict[str, dict]) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def send_telegram_alert(message: str) -> None:
    if not BOT_TOKEN or not CHAT_IDS:
        print("BOT_TOKEN یا CHAT_IDS تنظیم نشده است؛ پیام ارسال نشد.")
        return

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    for chat_id in CHAT_IDS:
        try:
            r = requests.post(
                api_url,
                json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
                timeout=15,
            )
            r.raise_for_status()
        except Exception as err:
            print(f"خطا در ارسال پیام به {chat_id}: {err}")


def main() -> None:
    items, err_msg, raw_data = fetch_items()
    if err_msg:
        print(err
