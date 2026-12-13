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
STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
BLOCKED_FILE = Path(os.getenv("BLOCKED_FILE", "blocked_items.json"))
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
MAX_PER_GEM = 3
MAX_TG_LEN = 3500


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


def send_plain(chat_id: str, text: str, with_keyboard: bool = False) -> None:
    payload: dict = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if with_keyboard:
        payload["reply_markup"] = get_keyboard()

    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json=payload,
        timeout=15,
    )
    if not r.ok:
        print(f"Telegram API error ({r.status_code}): {r.text}")
        r.raise_for_status()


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
                "text": "⏳ درخواست ثبت شد، در حال آماده‌سازی لیست...",
                "disable_notification": True,
            },
            timeout=10,
        )
    except Exception:
        pass


def handle_block_command(raw_text: str, state: dict[str, dict], blocked: dict[str, dict]) -> str:
    parts = raw_text.strip().split()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if not arg or arg.lower() == "list":
        if not blocked:
            return "📭 در حال حاضر هیچ آیتمی بلاک نشده است."
        lines = [f"🚫 <b>لیست آیتم‌های بلاک‌شده ({len(blocked)} مورد):</b>", "──────────────"]
        for idx, (item_id, info) in enumerate(blocked.items(), start=1):
            gems_txt = " / ".join(info.get("prismatic_gems") or []) or "بدون جم"
            price_val = info.get("price")
            price_txt = f"${float(price_val):.2f}" if price_val is not None else "نامشخص"
            lines.append(
                f"\n<b>{idx}.</b> <code>{html.escape(item_id)}</code>\n"
                f"💎 {html.escape(gems_txt)} — 💵 <b>{price_txt}</b>"
            )
        lines.append("\nبرای آزادسازی: <code>/unblock شناسه</code>")
        return "\n".join(lines)

    matched_id = None
    if arg in state:
        matched_id = arg
    else:
        for k in state:
            if k.lower().startswith(arg.lower()):
                matched_id = k
                break

    if not matched_id:
        return f"❌ آیتمی با شناسه <code>{html.escape(arg)}</code> در لیست فعلی پیدا نشد."

    entry = state[matched_id]
    blocked[matched_id] = {
        "title": entry.get("title", "Fractal Horns of Inner Abysm"),
        "prismatic_gems": entry.get("prismatic_gems", []),
        "price": entry.get("price"),
    }
    save_json_dict(BLOCKED_FILE, blocked)

    gems_txt = " / ".join(entry.get("prismatic_gems") or []) or "بدون جم"
    price_val = entry.get("price")
    price_txt = f"${float(price_val):.2f}" if price_val is not None else "نامشخص"
    return (
        f"🚫 آیتم بلاک شد:\n"
        f"شناسه: <code>{html.escape(matched_id)}</code>\n"
        f"💎 {html.escape(gems_txt)} — 💵 <b>{price_txt}</b>\n"
        f"تا زمانی که در DMarket باشد دیگر پیام نمی‌دهد."
    )


def handle_unblock_command(raw_text: str, blocked: dict[str, dict]) -> str:
    parts = raw_text.strip().split()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if not arg:
        return "⚠️ لطفاً شناسه را وارد کنید. مثال:\n<code>/unblock شناسه</code>"

    matched_id = None
    if arg in blocked:
        matched_id = arg
    else:
        for k in list(blocked.keys()):
            if k.lower().startswith(arg.lower()):
                matched_id = k
                break

    if not matched_id:
        return f"❌ شناسه <code>{html.escape(arg)}</code> در لیست بلاک‌ها نیست."

    blocked.pop(matched_id, None)
    save_json_dict(BLOCKED_FILE, blocked)
    return f"✅ آیتم <code>{html.escape(matched_id)}</code> از حالت بلاک خارج شد."


def build_grouped_gem_list(state: dict[str, dict], blocked: dict[str, dict]) -> list[tuple[str, list[float]]]:
    prices_by_gem: dict[str, list[float]] = defaultdict(list)

    for offer_id, entry in state.items():
        if offer_id in blocked:
            continue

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

        for g in gems:
            gem_name = str(g or "").strip()
            if not gem_name:
                continue
            if gem_name.lower() in EXCLUDED_GEMS:
                continue
            prices_by_gem[gem_name].append(price_val)

    groups: list[tuple[float, str, list[float]]] = []
    for gem_name, p_list in prices_by_gem.items():
        p_list.sort()
        top_prices = p_list[:MAX_PER_GEM]
        if top_prices:
            groups.append((top_prices[0], gem_name, top_prices))

    groups.sort(key=lambda x: (x[0], x[1].lower()))
    return [(gem_name, top_prices) for _min_p, gem_name, top_prices in groups]


def build_message_chunks(groups: list[tuple[str, list[float]]]) -> list[str]:
    if not groups:
        return ["📭 هیچ جم مجازی در seen_items.json پیدا نشد."]

    header = f"💎 <b>لیست جم‌ها (حداکثر {MAX_PER_GEM} قیمت ارزان‌تر از هر جم)</b>\n──────────────"
    footer = (
        "\n──────────────\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )

    chunks: list[str] = []
    current = header
    part_num = 1

    for gem_name, prices in groups:
        safe_gem = html.escape(gem_name)
        price_lines = "\n".join(f"  • <b>${p:.2f}</b>" for p in prices)
        block = f"\n💎 <b>{safe_gem}</b>\n{price_lines}"

        if len(current) + len(block) + len(footer) > MAX_TG_LEN:
            chunks.append(current)
            part_num += 1
            current = f"💎 <b>ادامه لیست (بخش {part_num})</b>\n──────────────{block}"
        else:
            current += block

    current += footer
    chunks.append(current)
    return chunks


def send_list_to_chat(chat_id: str, groups: list[tuple[str, list[float]]]) -> None:
    chunks = build_message_chunks(groups)
    for i, text in enumerate(chunks):
        send_plain(chat_id, text, with_keyboard=(i == len(chunks) - 1))


def main() -> None:
    if not BOT_TOKEN:
        print("توکن ربات در متغیرهای محیطی یافت نشد.")
        return

    params: dict = {"timeout": 1}
    last_offset = load_offset()
    if last_offset is not None:
        params["offset"] = last_offset

    resp = requests.get(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params=params,
        timeout=15,
    )
    resp.raise_for_status()
    updates = resp.json().get("result") or []

    if not updates:
        print("آپدیت جدیدی در تلگرام نیست.")
        return

    state = load_json_dict(STATE_FILE)
    blocked = load_json_dict(BLOCKED_FILE)

    max_offset = last_offset or 0
    list_chats: set[str] = set()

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

            if cb_data == BUTTON_CALLBACK_DATA and chat_id:
                send_instant_ack(chat_id, cb_id=cb_id)
                list_chats.add(chat_id)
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
            raw_txt = str(msg.get("text") or "").strip()
            low_txt = raw_txt.lower()
            chat_id = str(((msg.get("chat") or {}).get("id")) or "").strip()
            if not chat_id:
                continue

            if low_txt in ("/list", "/start", "لیست"):
                send_instant_ack(chat_id)
                list_chats.add(chat_id)
            elif low_txt.startswith("/block"):
                reply = handle_block_command(raw_txt, state, blocked)
                send_plain(chat_id, reply, with_keyboard=True)
            elif low_txt.startswith("/unblock"):
                reply = handle_unblock_command(raw_txt, blocked)
                send_plain(chat_id, reply, with_keyboard=True)

    if max_offset > 0:
        save_offset(max_offset)

    if list_chats:
        groups = build_grouped_gem_list(state, blocked)
        for cid in list_chats:
            send_list_to_chat(cid, groups)


if __name__ == "__main__":
    main()
