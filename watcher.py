import hashlib
import hmac
import html
import json
import os
from pathlib import Path
import time
import requests

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
CHAT_IDS = [cid.strip() for cid in os.getenv("CHAT_IDS", "").split(",") if cid.strip()]

DMARKET_PUBLIC_KEY = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
DMARKET_PRIVATE_KEY = os.getenv("DMARKET_PRIVATE_KEY", "").strip()
DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")

ITEM_TITLE = os.getenv("ITEM_TITLE", "Fractal Horns of Inner Abysm").strip()
MAX_PRICE = float(os.getenv("MAX_PRICE", "300"))
LIMIT = int(os.getenv("LIMIT", "100"))

STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
BLOCKED_FILE = Path(os.getenv("BLOCKED_FILE", "blocked_items.json"))

EXCLUDED_GEMS = {
    "reflection's shade",
    "brusque britches beige",
    "dredge earth",
    "explosive burst",
}

MARKET_PAGE_URL = (
    "https://dmarket.com/ingame-items/item-list/dota2-skins"
    "?title=Fractal%20Horns%20of%20Inner%20Abysm&orderBy=updated&orderDir=desc"
)


def load_json_dict(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception as err:
        print(f"خطا در خواندن {path}: {err}")
    return {}


def save_json_dict(path: Path, data: dict[str, dict]) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def sign_dmarket_request(method: str, path_and_query: str, body: str = "") -> dict[str, str]:
    timestamp = str(int(time.time()))
    string_to_sign = f"{method.upper()}{path_and_query}{body}{timestamp}"

    headers: dict[str, str] = {
        "Accept": "application/json",
    }

    if DMARKET_PUBLIC_KEY and DMARKET_PRIVATE_KEY:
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


def collect_strings_from_obj(obj: object, out: list[str], depth: int = 0) -> None:
    if depth > 4 or obj is None:
        return
    if isinstance(obj, str):
        s = obj.strip()
        if s:
            out.append(s)
    elif isinstance(obj, list):
        for item in obj:
            collect_strings_from_obj(item, out, depth + 1)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if any(w in kl for w in ("gem", "prismatic", "paint", "effect", "name", "title", "value")):
                collect_strings_from_obj(v, out, depth + 1)


def extract_gems(offer: dict) -> list[str]:
    gems: list[str] = []

    extra = offer.get("extra")
    if extra is not None:
        raw_extra: list[str] = []
        collect_strings_from_obj(extra, raw_extra)
        for s in raw_extra:
            if s.lower() != ITEM_TITLE.lower() and not s.isdigit():
                gems.append(s)

    attrs = offer.get("attributes")
    if attrs is not None:
        raw_attrs: list[str] = []
        collect_strings_from_obj(attrs, raw_attrs)
        for s in raw_attrs:
            if s.lower() != ITEM_TITLE.lower() and not s.isdigit():
                gems.append(s)

    unique_gems: list[str] = []
    for g in gems:
        if g not in unique_gems:
            unique_gems.append(g)
    return unique_gems


def extract_price_usd(offer: dict) -> float | None:
    price_obj = offer.get("price")
    if isinstance(price_obj, dict):
        raw = price_obj.get("USD") or price_obj.get("amount") or price_obj.get("usd")
    else:
        raw = price_obj

    if raw is None:
        return None
    try:
        val = float(raw)
        if val > 10000:
            val = val / 100.0
        return round(val, 2)
    except (ValueError, TypeError):
        return None


def parse_offers_payload(data: dict) -> dict[str, dict]:
    objects = data.get("objects") or data.get("items") or []
    print(f"تعداد کل آفرهای دریافت‌شده: {len(objects)}")

    current_items: dict[str, dict] = {}
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        offer_id = str(obj.get("id") or obj.get("itemId") or obj.get("assetId") or "").strip()
        if not offer_id:
            continue

        title = str(obj.get("title") or ITEM_TITLE).strip()
        price = extract_price_usd(obj)
        if price is None or price > MAX_PRICE:
            continue

        gems = extract_gems(obj)
        current_items[offer_id] = {
            "title": title,
            "prismatic_gems": gems,
            "price": price,
        }
    return current_items


def fetch_offers() -> dict[str, dict] | None:
    encoded_title = requests.utils.quote(ITEM_TITLE)
    candidate_paths = [
        f"/marketplace-api/v1/items?gameId=a8db&title={encoded_title}&limit={LIMIT}&currency=USD",
        f"/exchange/v1/market/items?gameId=a8db&title={encoded_title}&limit={LIMIT}&offset=0&currency=USD",
    ]

    for path_and_query in candidate_paths:
        url = f"{DMARKET_API_URL}{path_and_query}"
        headers = sign_dmarket_request("GET", path_and_query)
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            if resp.status_code == 410:
                print(f"اندپوینت {path_and_query.split('?')[0]} منسوخ شده است (410).")
                continue
            resp.raise_for_status()
            return parse_offers_payload(resp.json() or {})
        except requests.HTTPError as err:
            print(f"خطای HTTP در {path_and_query.split('?')[0]}: {err}")
        except Exception as err:
            print(f"خطا در دریافت آفرها: {err}")

    return None


def send_telegram_alert(chat_id: str, item_id: str, item_info: dict) -> None:
    if not BOT_TOKEN:
        print("BOT_TOKEN خالی است؛ پیام ارسال نشد.")
        return
    title = html.escape(str(item_info.get("title") or ITEM_TITLE))
    gems = item_info.get("prismatic_gems") or []
    gem_text = html.escape(" / ".join(gems)) if gems else "نامشخص"
    price = float(item_info.get("price") or 0.0)
    short_id = html.escape(item_id[:8])

    text = (
        f"🔔 <b>{title}</b>\n"
        f"💎 جم: <b>{gem_text}</b>\n"
        f"💵 قیمت: <b>${price:.2f}</b>\n"
        f"🚫 بلاک: <code>/block {short_id}</code>\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )

    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    if not r.ok:
        print(f"خطا در ارسال پیام تلگرام ({r.status_code}): {r.text}")


def main() -> None:
    print(f"تعداد CHAT_IDS: {len(CHAT_IDS)} | BOT_TOKEN موجود است: {bool(BOT_TOKEN)}")
    seen_items = load_json_dict(STATE_FILE)
    blocked_items = load_json_dict(BLOCKED_FILE)

    current_items = fetch_offers()
    if current_items is None:
        print("دریافت لیست جدید از API ناموفق بود؛ اجرای gem_list.py ادامه می‌یابد.")
        return

    active_ids = set(current_items.keys())

    if blocked_items:
        cleaned_blocked = {k: v for k, v in blocked_items.items() if k in active_ids}
        removed_count = len(blocked_items) - len(cleaned_blocked)
        if removed_count > 0:
            print(f"{removed_count} آیتم بلاک‌شده از DMarket خارج شد و از بلاک آزاد گردید.")
            blocked_items = cleaned_blocked
            save_json_dict(BLOCKED_FILE, blocked_items)

    sent_count = 0
    for item_id, info in current_items.items():
        if item_id in blocked_items:
            continue

        gems = info.get("prismatic_gems") or []
        has_excluded_gem = any(
            str(g).strip().lower() in EXCLUDED_GEMS
            for g in gems
            if str(g).strip()
        )
        if has_excluded_gem:
            continue

        prev = seen_items.get(item_id)
        is_new = prev is None
        price_changed = (not is_new) and (prev.get("price") != info.get("price"))

        if is_new or price_changed:
            for cid in CHAT_IDS:
                send_telegram_alert(cid, item_id, info)
                sent_count += 1

    print(f"تعداد آیتم‌های بررسی‌شده: {len(current_items)} | تعداد پیام هشدار ارسال‌شده: {sent_count}")
    seen_items.update(current_items)
    save_json_dict(STATE_FILE, seen_items)


if __name__ == "__main__":
    main()import hashlib
import hmac
import html
import json
import os
from pathlib import Path
import time
import requests

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
CHAT_IDS = [cid.strip() for cid in os.getenv("CHAT_IDS", "").split(",") if cid.strip()]

DMARKET_PUBLIC_KEY = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
DMARKET_PRIVATE_KEY = os.getenv("DMARKET_PRIVATE_KEY", "").strip()
DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")

ITEM_TITLE = os.getenv("ITEM_TITLE", "Fractal Horns of Inner Abysm").strip()
MAX_PRICE = float(os.getenv("MAX_PRICE", "300"))
LIMIT = int(os.getenv("LIMIT", "100"))

STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
BLOCKED_FILE = Path(os.getenv("BLOCKED_FILE", "blocked_items.json"))

EXCLUDED_GEMS = {
    "reflection's shade",
    "brusque britches beige",
    "dredge earth",
    "explosive burst",
}

MARKET_PAGE_URL = (
    "https://dmarket.com/ingame-items/item-list/dota2-skins"
    "?title=Fractal%20Horns%20of%20Inner%20Abysm&orderBy=updated&orderDir=desc"
)


def load_json_dict(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception as err:
        print(f"خطا در خواندن {path}: {err}")
    return {}


def save_json_dict(path: Path, data: dict[str, dict]) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def sign_dmarket_request(method: str, path_and_query: str, body: str = "") -> dict[str, str]:
    timestamp = str(int(time.time()))
    string_to_sign = f"{method.upper()}{path_and_query}{body}{timestamp}"

    headers: dict[str, str] = {
        "Accept": "application/json",
    }

    if DMARKET_PUBLIC_KEY and DMARKET_PRIVATE_KEY:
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


def collect_strings_from_obj(obj: object, out: list[str], depth: int = 0) -> None:
    if depth > 4 or obj is None:
        return
    if isinstance(obj, str):
        s = obj.strip()
        if s:
            out.append(s)
    elif isinstance(obj, list):
        for item in obj:
            collect_strings_from_obj(item, out, depth + 1)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if any(w in kl for w in ("gem", "prismatic", "paint", "effect", "name", "title", "value")):
                collect_strings_from_obj(v, out, depth + 1)


def extract_gems(offer: dict) -> list[str]:
    gems: list[str] = []

    extra = offer.get("extra")
    if extra is not None:
        raw_extra: list[str] = []
        collect_strings_from_obj(extra, raw_extra)
        for s in raw_extra:
            if s.lower() != ITEM_TITLE.lower() and not s.isdigit():
                gems.append(s)

    attrs = offer.get("attributes")
    if attrs is not None:
        raw_attrs: list[str] = []
        collect_strings_from_obj(attrs, raw_attrs)
        for s in raw_attrs:
            if s.lower() != ITEM_TITLE.lower() and not s.isdigit():
                gems.append(s)

    unique_gems: list[str] = []
    for g in gems:
        if g not in unique_gems:
            unique_gems.append(g)
    return unique_gems


def extract_price_usd(offer: dict) -> float | None:
    price_obj = offer.get("price")
    if isinstance(price_obj, dict):
        raw = price_obj.get("USD") or price_obj.get("amount") or price_obj.get("usd")
    else:
        raw = price_obj

    if raw is None:
        return None
    try:
        val = float(raw)
        if val > 10000:
            val = val / 100.0
        return round(val, 2)
    except (ValueError, TypeError):
        return None


def parse_offers_payload(data: dict) -> dict[str, dict]:
    objects = data.get("objects") or data.get("items") or []
    print(f"تعداد کل آفرهای دریافت‌شده: {len(objects)}")

    current_items: dict[str, dict] = {}
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        offer_id = str(obj.get("id") or obj.get("itemId") or obj.get("assetId") or "").strip()
        if not offer_id:
            continue

        title = str(obj.get("title") or ITEM_TITLE).strip()
        price = extract_price_usd(obj)
        if price is None or price > MAX_PRICE:
            continue

        gems = extract_gems(obj)
        current_items[offer_id] = {
            "title": title,
            "prismatic_gems": gems,
            "price": price,
        }
    return current_items


def fetch_offers() -> dict[str, dict] | None:
    encoded_title = requests.utils.quote(ITEM_TITLE)
    candidate_paths = [
        f"/marketplace-api/v1/items?gameId=a8db&title={encoded_title}&limit={LIMIT}&currency=USD",
        f"/exchange/v1/market/items?gameId=a8db&title={encoded_title}&limit={LIMIT}&offset=0&currency=USD",
    ]

    for path_and_query in candidate_paths:
        url = f"{DMARKET_API_URL}{path_and_query}"
        headers = sign_dmarket_request("GET", path_and_query)
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            if resp.status_code == 410:
                print(f"اندپوینت {path_and_query.split('?')[0]} منسوخ شده است (410).")
                continue
            resp.raise_for_status()
            return parse_offers_payload(resp.json() or {})
        except requests.HTTPError as err:
            print(f"خطای HTTP در {path_and_query.split('?')[0]}: {err}")
        except Exception as err:
            print(f"خطا در دریافت آفرها: {err}")

    return None


def send_telegram_alert(chat_id: str, item_id: str, item_info: dict) -> None:
    if not BOT_TOKEN:
        print("BOT_TOKEN خالی است؛ پیام ارسال نشد.")
        return
    title = html.escape(str(item_info.get("title") or ITEM_TITLE))
    gems = item_info.get("prismatic_gems") or []
    gem_text = html.escape(" / ".join(gems)) if gems else "نامشخص"
    price = float(item_info.get("price") or 0.0)
    short_id = html.escape(item_id[:8])

    text = (
        f"🔔 <b>{title}</b>\n"
        f"💎 جم: <b>{gem_text}</b>\n"
        f"💵 قیمت: <b>${price:.2f}</b>\n"
        f"🚫 بلاک: <code>/block {short_id}</code>\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )

    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    if not r.ok:
        print(f"خطا در ارسال پیام تلگرام ({r.status_code}): {r.text}")


def main() -> None:
    print(f"تعداد CHAT_IDS: {len(CHAT_IDS)} | BOT_TOKEN موجود است: {bool(BOT_TOKEN)}")
    seen_items = load_json_dict(STATE_FILE)
    blocked_items = load_json_dict(BLOCKED_FILE)

    current_items = fetch_offers()
    if current_items is None:
        print("دریافت لیست جدید از API ناموفق بود؛ اجرای gem_list.py ادامه می‌یابد.")
        return

    active_ids = set(current_items.keys())

    if blocked_items:
        cleaned_blocked = {k: v for k, v in blocked_items.items() if k in active_ids}
        removed_count = len(blocked_items) - len(cleaned_blocked)
        if removed_count > 0:
            print(f"{removed_count} آیتم بلاک‌شده از DMarket خارج شد و از بلاک آزاد گردید.")
            blocked_items = cleaned_blocked
            save_json_dict(BLOCKED_FILE, blocked_items)

    sent_count = 0
    for item_id, info in current_items.items():
        if item_id in blocked_items:
            continue

        gems = info.get("prismatic_gems") or []
        has_excluded_gem = any(
            str(g).strip().lower() in EXCLUDED_GEMS
            for g in gems
            if str(g).strip()
        )
        if has_excluded_gem:
            continue

        prev = seen_items.get(item_id)
        is_new = prev is None
        price_changed = (not is_new) and (prev.get("price") != info.get("price"))

        if is_new or price_changed:
            for cid in CHAT_IDS:
                send_telegram_alert(cid, item_id, info)
                sent_count += 1

    print(f"تعداد آیتم‌های بررسی‌شده: {len(current_items)} | تعداد پیام هشدار ارسال‌شده: {sent_count}")
    seen_items.update(current_items)
    save_json_dict(STATE_FILE, seen_items)


if __name__ == "__main__":
    main()
