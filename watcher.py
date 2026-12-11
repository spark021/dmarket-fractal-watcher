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

MARKET_API_URL = "https://api.dmarket.com/exchange/v1/market/items"
MARKET_PARAMS = {
    "gameId": "a8db",
    "title": ITEM_TITLE,
    "limit": 50,
    "offset": 0,
    "orderBy": "updated",
    "orderDir": "desc",
}
MARKET_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
}
MARKET_PAGE_URL = (
    "https://dmarket.com/ingame-items/item-list/dota2-skins"
    "?title=Fractal%20Horns%20of%20Inner%20Abysm&orderBy=updated&orderDir=desc"
)


def fetch_items() -> list[dict]:
    resp = requests.get(MARKET_API_URL, params=MARKET_PARAMS, headers=MARKET_HEADERS, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict):
        return data.get("objects") or data.get("items") or data.get("data") or []
    return []


def extract_id(item: dict) -> str:
    return str(
        item.get("itemId")
        or item.get("id")
        or item.get("assetId")
        or item.get("classId")
        or ""
    ).strip()


def extract_gem_color(item: dict) -> str:
    extra = item.get("extra") or {}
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
        return set(data) if isinstance(data, list) else set()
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
            requests.post(
                api_url,
                json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
                timeout=15,
            )
        except Exception as err:
            print(f"خطا در ارسال پیام به {chat_id}: {err}")


def main() -> None:
    items = fetch_items()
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
                })

    save_seen_ids(current_ids)

    if newly_added_items:
        count = len(newly_added_items)
        lines = [
            f"🔔 <b>{count}</b> آیتم جدید از <b>{ITEM_TITLE}</b> در DMarket بارگذاری شد:\n"
        ]
        for idx, item in enumerate(newly_added_items, start=1):
            lines.append(
                f"{idx}. رنگ جم: <b>{item['gem']}</b> | شناسه: <code>{item['id']}</code>"
            )
        lines.append(f'\n🔗 <a href="{MARKET_PAGE_URL}">مشاهده در DMarket</a>')
        send_telegram_alert("\n".join(lines))
        print(f"ارسال شد: {count} آیتم جدید.")
    else:
        print("آیتم جدید با رنگ جم غیرمجاز یافت نشد.")


if __name__ == "__main__":
    main()
