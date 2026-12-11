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

# فقط آدرس‌هایی که در همین گفتگو با آن‌ها کار کرده‌ایم؛ بدون حدس زدن دامنه‌های ناموجود
MARKET_ENDPOINTS = [
    "https://api.dmarket.com/exchange/v1/market/items",
]

MARKET_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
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


def fetch_items() -> tuple[list[dict], str | None]:
    params = {
        "gameId": "a8db",
        "title": ITEM_TITLE,
        "limit": 50,
        "offset": 0,
        "orderBy": "updated",
        "orderDir": "desc",
    }

    for url in MARKET_ENDPOINTS:
        try:
            resp = requests.get(
                url,
                params=params,
                headers=MARKET_HEADERS,
                timeout=20,
            )
            if resp.status_code == 410:
                return [], f"اندپوینت {url} خطای 410 Gone داد (توسط DMarket غیرفعال شده است)."
            resp.raise_for_status()
            return extract_items_list(resp.json()), None
        except requests.RequestException as err:
            return [], f"خطا در اتصال به {url}: {err}"

    return [], "هیچ اندپوینت فعالی تعریف نشده است."


def extract_id(item: dict) -> str:
    for key in ("itemId", "id", "assetId", "classId"):
        val = item.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            return str(val).strip()
    return ""


def extract_price_usd(item: dict) -> str:
    price = item.get("price")
    if isinstance(price, dict):
        usd = price.get("USD") or price.get("usd") or price.get("amount")
        if usd is not None:
            try:
                val = float(usd)
                if val > 500:
                    val = val / 100.0
                return f"${val:.2f}"
            except (ValueError, TypeError):
                return str(usd)
    elif price is not None:
        return str(price)
    return "نامشخص"


def extract_gem_color(item: dict) -> str:
    extra = item.get("extra")
    if isinstance(extra, dict):
        for key in ("paintColor", "gemColor", "color", "name"):
            val = extra.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()

    for key in ("title", "name", "description"):
        val = item.get(key)
        if isinstance(val, str) and EXCLUDED_GEM.lower() in val.lower():
            return EXCLUDED_GEM

    return "Unknown"


def load_seen_ids() -> set[str]:
    if not STATE_FILE.exists():
        return set()
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return set(str(x) for x in data) if isinstance(data, list) else set()
    except Exception:
        return set()


def save_seen_ids(ids: set[str]) -> None:
    STATE_FILE.write_text(
        json.dumps(sorted(ids), ensure_ascii=False, indent=2),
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
    items, err_msg = fetch_items()
    if err_msg:
        print(err_msg)
        print("برای ادامه نیاز به آدرس API فعال بازار DMarket در fetch_items داریم.")
        return

    previous_ids = load_seen_ids()
    is_initial_run = not STATE_FILE.exists()

    current_ids: set[str] = set()
    newly_added_items: list[dict] = []

    for item in items:
        item_id = extract_id(item)
        if not item_id:
            continue
        current_ids.add(item_id)

        if not is_initial_run and item_id not in previous_ids:
            gem = extract_gem_color(item)
            if gem.lower() != EXCLUDED_GEM.lower():
                newly_added_items.append({
                    "id": item_id,
                    "gem": gem,
                    "price": extract_price_usd(item),
                })

    save_seen_ids(current_ids)

    if is_initial_run:
        print(f"اجرای اولیه انجام شد؛ {len(current_ids)} آیتم در seen_items.json ثبت شد.")
        return

    if newly_added_items:
        count = len(newly_added_items)
        lines = [
            f"🔔 <b>{count}</b> آیتم جدید از <b>{ITEM_TITLE}</b> در DMarket بارگذاری شد:\n"
        ]
        for idx, item in enumerate(newly_added_items, start=1):
            lines.append(
                f"{idx}. رنگ جم: <b>{item['gem']}</b> | قیمت: <b>{item['price']}</b> | شناسه: <code>{item['id']}</code>"
            )
        lines.append(f'\n🔗 <a href="{MARKET_PAGE_URL}">مشاهده در DMarket</a>')
        send_telegram_alert("\n".join(lines))
        print(f"ارسال شد: {count} آیتم جدید.")
    else:
        print("آیتم جدید با رنگ جم غیرمجاز یافت نشد.")


if __name__ == "__main__":
    main()
