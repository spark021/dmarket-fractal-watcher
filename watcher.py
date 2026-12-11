import base64
import html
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

DOTA2_GAME_ID = "9a92"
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


def fetch_all_fractal_offers() -> tuple[list[dict], str | None]:
    all_items: list[dict] = []
    cursor = ""
    session = requests.Session()

    while True:
        params: dict[str, str] = {
            "gameId": DOTA2_GAME_ID,
            "title": ITEM_TITLE,
            "limit": "100",
            "orderBy": "createdAt",
            "orderDir": "desc",
        }
        if cursor:
            params["cursor"] = cursor

        try:
            req = requests.Request("GET", f"{API_HOST}{OFFERS_PATH}", params=params)
            prepared = req.prepare()
            path_with_query = prepared.url.replace(API_HOST, "", 1)
            headers = build_signed_headers("GET", path_with_query, body="")
            prepared.headers.update(headers)

            resp = session.send(prepared, timeout=20)
            resp.raise_for_status()
            data = resp.json()
        except Exception as err:
            return [], f"خطا در دریافت لیست آفرها: {err}"

        if not isinstance(data, dict):
            break

        page_items = data.get("items")
        if isinstance(page_items, list):
            for it in page_items:
                if isinstance(it, dict):
                    all_items.append(it)

        next_cursor = str(data.get("cursor") or "").strip()
        if not next_cursor or next_cursor == cursor or not page_items:
            break
        cursor = next_cursor

    return all_items, None


def extract_offer_id(item: dict) -> str:
    for key in ("offerId", "id"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    attrs = item.get("attributes")
    if isinstance(attrs, dict) and isinstance(attrs.get("id"), str):
        return attrs["id"].strip()
    return ""


def extract_title(item: dict) -> str:
    attrs = item.get("attributes")
    if isinstance(attrs, dict) and isinstance(attrs.get("title"), str) and attrs["title"].strip():
        return attrs["title"].strip()
    if isinstance(item.get("title"), str) and item["title"].strip():
        return item["title"].strip()
    return ITEM_TITLE


def extract_price_usd(item: dict) -> float | None:
    price_cents = item.get("priceCents")
    if price_cents is not None:
        try:
            return round(float(price_cents) / 100.0, 2)
        except (ValueError, TypeError):
            return None
    return None


def format_price_usd(val: float | None) -> str:
    if val is None:
        return "نامشخص"
    return f"${val:.2f}"


def extract_prismatic_gems(item: dict) -> list[str]:
    attrs = item.get("attributes")
    if not isinstance(attrs, dict):
        return []
    dota2 = attrs.get("dota2")
    if not isinstance(dota2, dict):
        return []
    gems = dota2.get("gems")
    if not isinstance(gems, list):
        return []

    prismatic_names: list[str] = []
    for g in gems:
        if not isinstance(g, dict):
            continue
        gem_type = str(g.get("type") or "").strip().lower()
        gem_name = str(g.get("name") or "").strip()
        if ("prismatic" in gem_type or "prismatic" in gem_name.lower()) and gem_name:
            prismatic_names.append(gem_name)
    return prismatic_names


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


def format_telegram_message(alerts: list[dict]) -> str:
    header = (
        f"🔔 <b>{len(alerts)} مورد جدید یا تغییر قیمت پیدا شد</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━"
    )
    blocks: list[str] = [header]

    for idx, entry in enumerate(alerts, start=1):
        safe_title = html.escape(entry["title"])
        safe_gem = html.escape(entry["gem"])
        safe_price = html.escape(entry["price_text"])
        safe_id = html.escape(entry["id"])

        if entry["kind"] == "جدید":
            status_line = "🆕 وضعیت: <b>آگهی جدید</b>"
        else:
            status_line = "📉📈 وضعیت: <b>تغییر قیمت</b>"

        block = (
            f"\n<b>{idx}. {safe_title}</b>\n"
            f"{status_line}\n"
            f"💎 جم Prismatic: <b>{safe_gem}</b>\n"
            f"💵 قیمت: <b>{safe_price}</b>\n"
            f"🆔 شناسه: <code>{safe_id}</code>"
        )
        blocks.append(block)

    footer = (
        f"\n━━━━━━━━━━━━━━━━━━━━\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )
    blocks.append(footer)
    return "\n".join(blocks)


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
    items, err_msg = fetch_all_fractal_offers()
    if err_msg:
        print(err_msg)
        return

    print(f"تعداد کل آفرهای دریافت‌شده: {len(items)}")

    prev_state = load_seen_state()
    is_initial_run = len(prev_state) == 0 and not STATE_FILE.exists()

    next_state: dict[str, dict] = {}
    alerts: list[dict] = []
    no_prismatic_count = 0
    excluded_gem_count = 0

    for item in items:
        offer_id = extract_offer_id(item)
        if not offer_id:
            continue

        title = extract_title(item)
        price_val = extract_price_usd(item)
        prismatic_gems = extract_prismatic_gems(item)

        next_state[offer_id] = {
            "title": title,
            "prismatic_gems": prismatic_gems,
            "price": price_val,
        }

        if not prismatic_gems:
            no_prismatic_count += 1
            continue

        allowed_gems = [
            g for g in prismatic_gems if g.lower() != EXCLUDED_GEM.lower()
        ]
        if not allowed_gems:
            excluded_gem_count += 1
            continue

        gem_label = " / ".join(allowed_gems)
        prev_entry = prev_state.get(offer_id)
        if is_initial_run:
            continue

        if prev_entry is None:
            alerts.append({
                "kind": "جدید",
                "id": offer_id,
                "title": title,
                "gem": gem_label,
                "price_text": format_price_usd(price_val),
            })
        else:
            prev_price = prev_entry.get("price")
            if price_val is not None and prev_price is not None and price_val != prev_price:
                alerts.append({
                    "kind": "آپدیت قیمت",
                    "id": offer_id,
                    "title": title,
                    "gem": gem_label,
                    "price_text": f"{format_price_usd(prev_price)} ⬅️ {format_price_usd(price_val)}",
                })

    save_seen_state(next_state)

    eligible_count = len(next_state) - no_prismatic_count - excluded_gem_count
    print(
        f"بدون Prismatic Gem: {no_prismatic_count} | "
        f"فقط {EXCLUDED_GEM}: {excluded_gem_count} | "
        f"واجد شرایط: {eligible_count}"
    )

    if is_initial_run:
        print(f"اجرای اولیه انجام شد؛ {len(next_state)} آفر در seen_items.json ثبت شد.")
        return

    if alerts:
        send_telegram_alert(format_telegram_message(alerts))
        print(f"ارسال شد: {len(alerts)} پیام تلگرام.")
    else:
        print("آفر جدید یا تغییر قیمتی با Prismatic Gem مجاز یافت نشد.")


if __name__ == "__main__":
    main()
