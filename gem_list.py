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
PROCESSED_FILE = Path(os.getenv("PROCESSED_FILE", "processed_updates.json"))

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


def load_processed() -> dict:
    if not PROCESSED_FILE.exists():
        return {"update_ids": [], "message_ids": []}
    try:
        data = json.loads(PROCESSED_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "update_ids": [int(x) for x in (data.get("update_ids") or []) if str(x).isdigit()],
                "message_ids": [int(x) for x in (data.get("message_ids") or []) if str(x).isdigit()],
            }
    except Exception:
        pass
    return {"update_ids": [], "message_ids": []}


def save_processed(proc: dict) -> None:
    proc["update_ids"] = proc.get("update_ids", [])[-500:]
    proc["message_ids"] = proc.get("message_ids", [])[-500:]
    PROCESSED_FILE.write_text(
        json.dumps(proc, ensure_ascii=False, indent=2),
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
    TG_OFFSET_FILE.write_text(f"{offset}\n", encoding="utf-8")


def send_message(chat_id: str, text: str) -> None:
    if not BOT_TOKEN:
        return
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
        print(f"Telegram API error ({r.status_code}): {r.text}")
        r.raise_for_status()


def find_matching_key(target: str, mapping: dict[str, dict]) -> str | None:
    if target in mapping:
        return target
    low = target.lower()
    for k in mapping:
        if k.lower() == low or k.lower().startswith(low):
            return k
    return None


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
            short_id = item_id[:8]
            lines.append(
                f"\n<b>{idx}.</b> <code>{html.escape(short_id)}</code>\n"
                f"💎 {html.escape(gems_txt)} — 💵 <b>{price_txt}</b>"
            )
        lines.append("\nبرای آزادسازی: <code>/unblock کد</code>")
        return "\n".join(lines)

    matched_id = find_matching_key(arg, state) or find_matching_key(arg, blocked)
    if not matched_id:
        return f"❌ آیتمی با کد <code>{html.escape(arg)}</code> در لیست فعلی پیدا نشد."

    entry = state.get(matched_id) or blocked.get(matched_id) or {}
    blocked[matched_id] = {
        "title": entry.get("title", "Fractal Horns of Inner Abysm"),
        "prismatic_gems": entry.get("prismatic_gems", []),
        "price": entry.get("price"),
    }
    save_json_dict(BLOCKED_FILE, blocked)

    gems_txt = " / ".join(entry.get("prismatic_gems") or []) or "بدون جم"
    price_val = entry.get("price")
    price_txt = f"${float(price_val):.2f}" if price_val is not None else "نامشخص"
    short_id = matched_id[:8]
    return (
        f"🚫 آیتم بلاک شد:\n"
        f"کد: <code>{html.escape(short_id)}</code>\n"
        f"💎 {html.escape(gems_txt)} — 💵 <b>{price_txt}</b>"
    )


def handle_unblock_command(raw_text: str, blocked: dict[str, dict]) -> str:
    parts = raw_text.strip().split()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if not arg:
        return "⚠️ لطفاً کد آیتم را وارد کنید. مثال:\n<code>/unblock کد</code>"

    matched_id = find_matching_key(arg, blocked)
    if not matched_id:
        return f"❌ کد <code>{html.escape(arg)}</code> در لیست بلاک‌ها نیست."

    info = blocked.pop(matched_id)
    save_json_dict(BLOCKED_FILE, blocked)
    gems_txt = " / ".join(info.get("prismatic_gems") or []) or "بدون جم"
    return f"✅ آیتم <code>{html.escape(matched_id[:8])}</code> ({html.escape(gems_txt)}) آزاد شد."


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
    for text in chunks:
        send_message(chat_id, text)


def main() -> None:
    if not BOT_TOKEN:
        print("توکن ربات در متغیرهای محیطی یافت نشد.")
        return

    last_offset = load_offset()
    params: dict = {"timeout": 1, "allowed_updates": ["message"]}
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

    proc = load_processed()
    seen_upd_set = set(proc["update_ids"])
    seen_msg_set = set(proc["message_ids"])

    max_seen_update_id: int | None = None
    commands_to_run: list[tuple[str, str]] = []

    for upd in updates:
        if not isinstance(upd, dict):
            continue
        upd_id = upd.get("update_id")
        if isinstance(upd_id, int):
            if max_seen_update_id is None or upd_id > max_seen_update_id:
                max_seen_update_id = upd_id
            if upd_id in seen_upd_set:
                continue

        msg = upd.get("message")
        if isinstance(msg, dict):
            msg_id = msg.get("message_id")
            if isinstance(msg_id, int) and msg_id in seen_msg_set:
                continue

            raw_txt = str(msg.get("text") or "").strip()
            low_txt = raw_txt.lower()
            chat_id = str(((msg.get("chat") or {}).get("id")) or "").strip()
            if not chat_id or not raw_txt:
                continue

            is_cmd = (
                low_txt in ("/list", "/start", "لیست")
                or low_txt.startswith("/block")
                or low_txt.startswith("/unblock")
            )
            if is_cmd:
                commands_to_run.append((chat_id, raw_txt))
                if isinstance(upd_id, int):
                    seen_upd_set.add(upd_id)
                    proc["update_ids"].append(upd_id)
                if isinstance(msg_id, int):
                    seen_msg_set.add(msg_id)
                    proc["message_ids"].append(msg_id)

    if max_seen_update_id is not None:
        save_offset(max_seen_update_id + 1)
    save_processed(proc)

    if not commands_to_run:
        return

    state = load_json_dict(STATE_FILE)
    blocked = load_json_dict(BLOCKED_FILE)

    for chat_id, raw_txt in commands_to_run:
        low_txt = raw_txt.lower()
        if low_txt in ("/list", "/start", "لیست"):
            groups = build_grouped_gem_list(state, blocked)
            send_list_to_chat(chat_id, groups)
        elif low_txt.startswith("/block"):
            reply = handle_block_command(raw_txt, state, blocked)
            send_message(chat_id, reply)
        elif low_txt.startswith("/unblock"):
            reply = handle_unblock_command(raw_txt, blocked)
            send_message(chat_id, reply)


if __name__ == "__main__":
    main()
