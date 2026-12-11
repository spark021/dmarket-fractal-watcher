import html
import json
import os
from pathlib import Path
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
RAW_CHAT_IDS = os.getenv("CHAT_IDS", "").strip()
CHAT_IDS = [cid.strip() for cid in RAW_CHAT_IDS.split(",") if cid.strip()]

DEFAULT_TITLE = os.getenv("ITEM_TITLE", "Fractal Horns of Inner Abysm").strip()
STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
TG_OFFSET_FILE = Path(os.getenv("TG_OFFSET_FILE", "tg_offset.txt"))

# جم‌هایی که باید از لیست حذف شوند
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

BUTTON_CALLBACK_DATA = "list_special_gems"


def load_seen_items() -> dict[str, dict]:
    if not STATE_FILE.exists():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception as err:
        print(f"خطا در خواندن seen_items.json: {err}")
    return {}


def extract_gems_from_entry(entry: dict) -> list[str]:
    gems_out: list[str] = []

    raw_list = entry.get("prismatic_gems")
    if isinstance(raw_list, list):
        for g in raw_list:
            name = str(g or "").strip()
            if name and name not in gems_out:
                gems_out.append(name)

    single_gem = str(entry.get("prismatic_gem") or "").strip()
    if single_gem and single_gem not in gems_out:
        gems_out.append(single_gem)

    return gems_out


def extract_price_from_entry(entry: dict) -> float | None:
    price = entry.get("price")
    if price is None:
        return None
    try:
        return round(float(price), 2)
    except (ValueError, TypeError):
        return None


def load_offset() -> int | None:
    if not TG_OFFSET_FILE.exists():
        return None
    try:
        raw = TG_OFFSET_FILE.read_text(encoding="utf-8").strip()
        return int(raw) if raw else None
    except Exception:
        return None


def save_offset(offset: int) -> None:
    TG_OFFSET_FILE.write_text(str(offset), encoding="utf-8")


def get_keyboard() -> dict:
    return {
        "inline_keyboard": [
            [
                {
                    "text": "📋 لیست قیمت جم‌های خاص (کم به زیاد)",
                    "callback_data": BUTTON_CALLBACK_DATA,
                }
            ]
        ]
    }


def build_sorted_list_from_state(state: dict[str, dict]) -> str:
    rows: list[dict] = []

    for _offer_id, entry in state.items():
        price_val = extract_price_from_entry(entry)
        if price_val is None:
            continue

        gems = extract_gems_from_entry(entry)
        if not gems:
            continue

        allowed_gems = [
            g for g in gems if g.strip().lower() not in EXCLUDED_GEMS
        ]
        if not allowed_gems:
            continue

        title = str(entry.get("title") or DEFAULT_TITLE).strip() or DEFAULT_TITLE
        rows.append({
            "title": title,
            "gem": " / ".join(allowed_gems),
            "price": price_val,
        })

    rows.sort(key=lambda x: x["price"])

    if not rows:
        return (
            "📭 در حال حاضر در اطلاعات ثبت‌شده هیچ آگهی با جم‌های مجاز "
            "(غیر از موارد حذف‌شده) پیدا نشد."
        )

    lines = [
        f"📊 <b>لیست قیمت جم‌های خاص ({len(rows)} مورد - کم به زیاد)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for idx, row in enumerate(rows, start=1):
        safe_title = html.escape(row["title"])
        safe_gem = html.escape(row["gem"])
        lines.append(
            f"\n<b>{idx}. {safe_title}</b>\n"
            f"💎 جم: <b>{safe_gem}</b>\n"
            f"💵 قیمت: <b>${row['price']:.2f}</b>"
        )

    lines.append(
        "\n━━━━━━━━━━━━━━━━━━━━\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )
    return "\n".join(lines)


def send_message(chat_id: str, text: str) -> None:
    if not BOT_TOKEN:
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        r = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "reply_markup": get_keyboard(),
            },
            timeout=15,
        )
        r.raise_for_status()
    except Exception as err:
        print(f"خطا در ارسال پیام به {chat_id}: {err}")


def main() -> None:
    if not BOT_TOKEN:
        print("BOT_TOKEN تنظیم نشده است.")
        return

    params: dict = {"timeout": 1}
    last_offset = load_offset()
    if last_offset is not None:
        params["offset"] = last_offset

    try:
        resp = requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        updates = resp.json().get("result") or []
    except Exception as err:
        print(f"خطا در دریافت آپدیت‌های تلگرام: {err}")
        return

    if not updates:
        print("درخواست جدیدی از تلگرام ثبت نشده است.")
        return

    max_offset = last_offset or 0
    target_chats: set[str] = set()

    for upd in updates:
        if not isinstance(upd, dict):
            continue
        upd_id = upd.get("update_id")
        if isinstance(upd_id, int) and upd_id >= max_offset:
            max_offset = upd_id + 1

        cb = upd.get("callback_query")
        if isinstance(cb, dict):
            cb_id = cb.get("id")
            cb_data = cb.get("data")
            chat = ((cb.get("message") or {}).get("chat")) or {}
            chat_id = str(chat.get("id") or "").strip()

            if cb_id:
                try:
                    requests.post(
                        f"https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery",
                        json={"callback_query_id": cb_id, "text": "در حال آماده‌سازی لیست..."},
                        timeout=10,
                    )
                except Exception:
                    pass

            if cb_data == BUTTON_CALLBACK_DATA and chat_id:
                if not CHAT_IDS or chat_id in CHAT_IDS:
                    target_chats.add(chat_id)

        msg = upd.get("message")
        if isinstance(msg, dict):
            txt = str(msg.get("text") or "").strip().lower()
            chat_id = str(((msg.get("chat") or {}).get("id")) or "").strip()
            if txt in ("/list", "/start", "لیست") and chat_id:
                if not CHAT_IDS or chat_id in CHAT_IDS:
                    target_chats.add(chat_id)

    if max_offset > 0:
        save_offset(max_offset)

    if not target_chats:
        print("درخواست مرتبط با لیست جم‌ها ثبت نشده است.")
        return

    state = load_seen_items()
    msg_text = build_sorted_list_from_state(state)
    for cid in target_chats:
        send_message(cid, msg_text)
    print(f"لیست از seen_items.json برای {len(target_chats)} چت ارسال شد.")


if __name__ == "__main__":
    main()
