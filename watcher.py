import base64
import json
import os
from pathlib import Path
import time
import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
RAW_CHAT_IDS = os.getenv("CHAT_IDS", "").strip()
CHAT_IDS = [cid.strip() for cid in RAW_CHAT_IDS.split(",") if cid.strip()]

DMARKET_PUBLIC_KEY = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
DMARKET_PRIVATE_KEY = os.getenv("DMARKET_PRIVATE_KEY", "").strip()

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

API_HOST = "https://api.dmarket.com"
OFFERS_PATH = "/marketplace-api/v2/offers"

MARKET_PAGE_URL = (
    "https://dmarket.com/ingame-items/item-list/dota2-skins"
    "?title=Fractal%20Horns%20of%20Inner%20Abysm&orderBy=updated&orderDir=desc"
)


def _load_ed25519_key(private_key_str: str) -> Ed25519PrivateKey:
    raw = private_key_str.strip()
    if "BEGIN" in raw and "PRIVATE KEY" in raw:
        key_obj = load_pem_private_key(raw.encode("utf-8"), password=None)
        if not isinstance(key_obj, Ed25519PrivateKey):
            raise ValueError("کلید خصوصی PEM از نوع Ed25519 نیست.")
        return key_obj

    try:
        key_bytes = bytes.fromhex(raw)
    except ValueError:
        key_bytes = base64.b64decode(raw)

    if len(key_bytes) == 64:
        key_bytes = key_bytes[:32]
    return Ed25519PrivateKey.from_private_bytes(key_bytes)


def build_signed_headers(method: str, path_with_query: str, body: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "User-Agent": "dmarket-fractal-watcher/1.0",
    }
    if DMARKET_PUBLIC_KEY and DMARKET_PRIVATE_KEY:
        timestamp = str(int(time.time()))
        signing_string = f"{method.upper()}{path_with_query}{body}{timestamp}"
        private_key = _load_ed25519_key(DMARKET_PRIVATE_KEY)
        signature_hex = private_key.sign(signing_string.encode("utf-8")).hex()
        headers["X-Api-Key"] = DMARKET_PUBLIC_KEY
        headers["X-Sign-Date"] = timestamp
        headers["X-Request-Sign"] = f"dmar ed25519 {signature_hex}"
    return headers


def extract_items_list(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("objects", "offers", "items", "data", "result"):
            val = payload.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def fetch_items() -> tuple[list[dict], str | None, dict | list | None]:
    params = {
        "gameId": "a8db",
        "title": ITEM_TITLE,
        "limit": 100,
        "offset": 0,
        "currency": "USD",
        "orderBy": "updated",
        "orderDir": "desc",
    }

    try:
        req = requests.Request("GET", f"{API_HOST}{OFFERS_PATH}", params=params)
        prepared = req.prepare()
        path_with_query = prepared.url.replace(API_HOST, "", 1)
        headers = build_signed_headers("GET", path_with_query, body="")
        prepared.headers.update(headers)

        session = requests.Session()
        resp = session.send(prepared, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        return extract_items_list(data), None, data
    except Exception as err:
        return [], f"خطا در دریافت لیست آیتم‌ها: {err}", None


def extract_id(item: dict) -> str:
    for key in ("offerId", "itemId", "id", "assetId", "classId"):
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
    price_cents = item.get("priceCents")
    if price_cents is not None:
        try:
            return round(float(price_cents) / 100.0, 2)
        except (ValueError, TypeError):
            pass

    price = item.get("price")
    if isinstance(price, dict):
        for k in ("USD", "usd", "amount"):
            usd = price.get(k)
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
                kl in ("paintcolor", "gemcolor", "color", "name", "title", "value")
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
    for container_key in ("extra", "attributes", "gems", "sockets", "stickers", "itemAttributes"):
        if container_key in item:
            found = _find_prismatic_in_container(item.get(container_key))
            if found:
                return found

    found_anywhere = _find_prismatic_in_container(item)
    if found_anywhere:
        return found_anywhere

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
        print(err_msg)
        return

    print(f"تعداد آیتم دریافتی: {len(items)}")

    if len(items) == 0 and isinstance(raw_data, dict):
        print(
            f"پاسخ خالی بود؛ کلیدهای JSON: {list(raw_data.keys())} | "
            f"نمونه: {str(raw_data)[:300]}"
        )
    elif len(items) > 0:
        sample = items[0]
        print(
            f"نمونه آیتم اول -> title: {sample.get('title')} | "
            f"price: {sample.get('price')} | extra: {sample.get('extra')}"
        )

    prev_state = load_seen_state()
    is_initial_run = len(prev_state) == 0 and not STATE_FILE.exists()

    next_state: dict[str, dict] = {}
    alerts: list[dict] = []
    no_prismatic_count = 0
    excluded_gem_count = 0
    non_variant_count = 0

    for item in items:
        item_id = extract_id(item)
        if not item_id:
            continue

        title = extract_title(item)
        price_val = extract_price_value(item)
        prismatic_gem = extract_prismatic_gem(item)

        next_state[item_id] = {
            "title": title,
            "prismatic_gem": prismatic_gem,
            "price": price_val,
        }

        if not is_tracked_variant(title):
            non_variant_count += 1
            continue

        if not prismatic_gem:
            no_prismatic_count += 1
            continue

        if prismatic_gem.lower() == EXCLUDED_GEM.lower():
            excluded_gem_count += 1
            continue

        prev_entry = prev_state.get(item_id)
        if is_initial_run:
            continue

        if prev_entry is None:
            alerts.append({
                "kind": "جدید",
                "id": item_id,
                "title": title,
                "gem": prismatic_gem,
                "price_text": format_price_usd(price_val),
            })
        else:
            prev_price = prev_entry.get("price")
            if price_val is not None and prev_price is not None and price_val != prev_price:
                alerts.append({
                    "kind": "آپدیت قیمت",
                    "id": item_id,
                    "title": title,
                    "gem": prismatic_gem,
                    "price_text": f"{format_price_usd(prev_price)} ⬅️ {format_price_usd(price_val)}",
                })

    save_seen_state(next_state)

    print(
        f"بدون Prismatic Gem: {no_prismatic_count} | "
        f"ردشده ({EXCLUDED_GEM}): {excluded_gem_count} | "
        f"خارج از نسخه‌ها: {non_variant_count}"
    )

    if is_initial_run:
        print(f"اجرای اولیه انجام شد؛ {len(next_state)} آیتم در seen_items.json ثبت شد.")
        return

    if alerts:
        lines = [
            f"🔔 <b>{len(alerts)}</b> مورد جدید یا آپدیت‌شده (Prismatic Gem) از <b>{ITEM_TITLE}</b>:\n"
        ]
        for idx, entry in enumerate(alerts, start=1):
            lines.append(
                f"{idx}. [{entry['kind']}] <b>{entry['title']}</b> | Prismatic Gem: <b>{entry['gem']}</b> | قیمت: <b>{entry['price_text']}</b> | شناسه: <code>{entry['id']}</code>"
            )
        lines.append(f'\n🔗 <a href="{MARKET_PAGE_URL}">مشاهده در DMarket</a>')
        send_telegram_alert("\n".join(lines))
        print(f"ارسال شد: {len(alerts)} پیام تلگرام.")
    else:
        print("آیتم جدید یا تغییر قیمتی با Prismatic Gem مجاز یافت نشد.")


if __name__ == "__main__":
    main()
