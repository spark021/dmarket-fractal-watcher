from collections import defaultdict
import html
import json
import os
from pathlib import Path
import requests

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
DEFAULT_TITLE = os.getenv("ITEM_TITLE", "Fractal Horns of Inner Abysm").strip()
STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
TG_OFFSET_FILE = Path(os.getenv("TG_OFFSET_FILE", "tg_offset.txt"))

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
MAX_PER_GEM = 2
MAX_TG_LEN = 3500


def load_seen_items() -> dict[str, dict]:
    if not STATE_FILE.exists():
        print(f"فایل {STATE_FILE} پیدا نشد.")
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception as err:
        print(f"خطا در خواندن seen_items.json: {err}")
    return {}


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


def send_instant_ack(chat_id: str, cb_id: str | None = None) -> None:
    if cb_id:
        try:
            requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery",
                json={
                    "callback_query_id": cb_id,
                    "text": "✅ درخواست ثبت شد؛ لیست در حال ارسال است...",
                    "show_alert": False,
                },
                timeout=10,
            )
        except Exception:
            pass

    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": "⏳ درخواست لیست ثبت شد، در حال آماده‌سازی و ارسال...",
                "disable_notification": True,
            },
            timeout=10,
        )
    except Exception:
        pass


def build_grouped_gem_list(state: dict[str, dict]) -> list[dict]:
    by_gem: dict[str, list[dict]] = defaultdict(list)

    for _offer_id, entry in state.items():
        price = entry.get("price")
        if price is None:
            continue
        try:
            price_val = round(float(price), 2)
        except (ValueError, TypeError):
            continue

        gems = entry.get("prismatic_gems")
        if not isinstance(gems, list) or not gems:
            continue

        title = str(entry.get("title") or DEFAULT_TITLE).strip() or DEFAULT_TITLE

        for g in gems:
            gem_name = str(g or "").strip()
            if not gem_name:
                continue
            if gem_name.lower() in EXCLUDED_GEMS:
                continue

            by_gem[gem_name].append({
                "title": title,
                "gem": gem_name,
                "price": price_val,
            })

    # مرتب‌سازی آیتم‌های هر جم از کم به زیاد و برداشتن حداکثر MAX_PER_GEM تا
    gem_groups: list[tuple[float, str, list[dict]]] = []
    for gem_name, items in by_gem.items():
        items.sort(key=lambda x: x["price"])
        top_items = items[:MAX_PER_GEM]
        if top_items:
            gem_groups.append((top_items[0]["price"], gem_name, top_items))

    # مرتب‌سازی گروه‌های جم بر اساس ارزان‌ترین قیمت هر جم
    gem_groups.sort(key=lambda x: (x[0], x[1].lower()))

    ordered_rows: list[dict] = []
    for _min_price, _gem_name, top_items in gem_groups:
        ordered_rows.extend(top_items)

    return ordered_rows


def build_message_chunks(rows: list[dict]) -> list[str]:
    if not rows:
        return ["📭 در حال حاضر آیتمی با جم‌های مجاز در seen_items.json پیدا نشد."]

    header = (
        f"📊 <b>لیست جم‌های خاص (حداکثر {MAX_PER_GEM} عدد از هر جم - پشت سر هم)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )
    footer = (
        "\n━━━━━━━━━━━━━━━━━━━━\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )

    chunks: list[str] = []
    current = header
    part_num = 1
    last_gem: str | None = None

    for idx, row in enumerate(rows, start=1):
        safe_title = html.escape(row["title"])
        safe_gem = html.escape(row["gem"])

        gem_header = ""
        if row["gem"] != last_gem:
            last_gem = row["gem"]
            gem_header = f"\n💎 <b>{safe_gem}</b>"

        block = (
            f"{gem_header}\n"
            f"<b>{idx}. {safe_title}</b> — 💵 <b>${row['price']:.2f}</b>"
        )

        if len(current) + len(block) + len(footer) > MAX_TG_LEN:
            chunks.append(current)
            part_num += 1
            current = (
                f"📊 <b>ادامه لیست جم‌های خاص (بخش {part_num})</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━{block}"
            )
        else:
            current += block

    current += footer
    chunks.append(current)
    return chunks


def send_list_to_chat(chat_id: str, rows: list[dict]) -> None:
    chunks = build_message_chunks(rows)
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    for i, text in enumerate(chunks):
        is_last = i == len(chunks) - 1
        payload: dict = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if is_last:
            payload["reply_markup"] = get_keyboard()

        r = requests.post(url, json=payload, timeout=15)
        if not r.ok:
            print(f"Telegram API error ({r.status_code}): {r.text}")
            r.raise_for_status()


def main() -> None:
    if not BOT_TOKEN:
        print("توکن ربات در متغیرهای محیطی یافت نشد.")
        return

    params: dict = {"timeout": 1}
    last_offset = load_offset()
    if last_offset is not None:
        params["offset"] = last_offset
    print(f"در حال دریافت آپدیت با offset={last_offset}...")

    resp = requests.get(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params=params,
        timeout=15,
    )
    resp.raise_for_status()
    updates = resp.json().get("result") or []
    print(f"تعداد آپدیت دریافت‌شده: {len(updates)}")

    if not updates:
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
            chat_id = str((((cb.get("message") or {}).get("chat")) or {}).get("id") or "").strip()
            print(f"کلیک دکمه در chat_id={chat_id} با data={cb_data}")

            if cb_data == BUTTON_CALLBACK_DATA and chat_id:
                send_instant_ack(chat_id, cb_id=cb_id)
                target_chats.add(chat_id)
            elif cb_id:
                try:
                    requests.post(
                        f"https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery",
                        json={"callback_query_id": cb_id, "text": "در حال ارسال..."},
                        timeout=10,
                    )
                except Exception:
                    pass

        msg = upd.get("message")
        if isinstance(msg, dict):
            txt = str(msg.get("text") or "").strip().lower()
            chat_id = str(((msg.get("chat") or {}).get("id")) or "").strip()
            print(f"پیام دریافت‌شده در chat_id={chat_id}: {txt}")
            if txt in ("/list", "/start", "لیست") and chat_id:
                send_instant_ack(chat_id)
                target_chats.add(chat_id)

    if max_offset > 0:
        save_offset(max_offset)

    if not target_chats:
        print("هیچ درخواست /list یا کلیک دکمه‌ای در آپدیت‌ها نبود.")
        return

    state = load_seen_items()
    rows = build_grouped_gem_list(state)
    for cid in target_chats:
        send_list_to_chat(cid, rows)
        print(f"لیست گروه‌بندی‌شده برای {cid} ارسال شد.")


if __name__ == "__main__":
    main()
