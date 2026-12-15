from collections import defaultdict
from datetime import datetime, timezone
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
STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
BLOCKED_FILE = Path(os.getenv("BLOCKED_FILE", "blocked_items.json"))
SOLD_FILE = Path(os.getenv("SOLD_FILE", "sold_items.json"))
TG_OFFSET_FILE = Path(os.getenv("TG_OFFSET_FILE", "tg_offset.txt"))
LAST_UPD_FILE = Path("last_update_id.txt")

MAX_CMD_AGE_SEC = 300  # ۵ دقیقه تا پیام‌های قدیمی در اجراهای تاخیری تکرار نشوند

EXCLUDED_GEMS = {
    "reflection's shade",
    "brusque britches beige",
    "dredge earth",
    "explosive burst",
}

NON_PRISMATIC_EXACT = {
    "empty socket",
    "dota 2",
    "dota2",
    "arcana",
    "terrorblade",
    "exalted",
    "inscribed",
    "corrupted",
    "autographed",
    "usd",
    "market",
    "team empire",
    "foulfell shard",
}

NON_PRISMATIC_KEYWORDS = (
    "autograph",
    "kills",
    "gold ",
    "destroyed",
    "victories",
    "first blood",
    "godlike",
    "games watched",
    "roshan",
    "barracks",
    "towers",
    "buildings",
    "couriers",
    "wards",
    "heroes",
    "assists",
    "deaths",
    "multi-hero",
    "sunder",
    "metamorphosis",
    "reflection",
    "conjure image",
    "socket",
    "rune",
    "kinetic",
    "ethereal",
    "spectator",
)

MARKET_PAGE_URL = (
    "https://dmarket.com/ingame-items/item-list/dota2-skins"
    "?title=Fractal%20Horns%20of%20Inner%20Abysm&orderBy=updated&orderDir=desc"
)

MAX_PER_GEM = 3
MAX_TG_LEN = 3500
HTTP = requests.Session()


def _should_retry_status(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def http_get_retry(
    url: str,
    *,
    params: dict | None = None,
    timeout: int = 15,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            resp = HTTP.get(url, params=params, timeout=timeout)
            if _should_retry_status(resp.status_code) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            return resp
        except requests.RequestException as err:
            if attempt == retries - 1:
                print(f"خطای شبکه در GET ({url}): {err}")
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def http_post_retry(
    url: str,
    *,
    json_payload: dict | None = None,
    timeout: int = 15,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            resp = HTTP.post(url, json=json_payload, timeout=timeout)
            if _should_retry_status(resp.status_code) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            return resp
        except requests.RequestException as err:
            if attempt == retries - 1:
                print(f"خطای شبکه در POST ({url}): {err}")
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def is_valid_prismatic_gem(name: str) -> bool:
    s = str(name or "").strip()
    if not s or len(s) < 2 or len(s) > 45:
        return False
    if ":" in s or s.isdigit() or s.startswith("http") or s.startswith("#"):
        return False
    low = s.lower()
    if low == "fractal horns of inner abysm" or low in NON_PRISMATIC_EXACT:
        return False
    if any(kw in low for kw in NON_PRISMATIC_KEYWORDS):
        return False
    return True


def clean_prismatic_list(gems: list) -> list[str]:
    cleaned: list[str] = []
    for g in gems or []:
        s = str(g or "").strip()
        if s.lower().startswith("prismatic:"):
            s = s.split(":", 1)[1].strip()
        if is_valid_prismatic_gem(s) and s not in cleaned:
            cleaned.append(s)
    return cleaned


def load_json_dict(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        pass
    return {}


def save_json_dict(path: Path, data: dict[str, dict]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_int(path: Path) -> int | None:
    if not path.exists():
        return None
    try:
        s = path.read_text(encoding="utf-8").strip()
        return int(s) if s else None
    except Exception:
        return None


def write_int(path: Path, val: int) -> None:
    path.write_text(f"{val}\n", encoding="utf-8")


def send_message(chat_id: str, text: str) -> None:
    if not BOT_TOKEN:
        return
    r = http_post_retry(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json_payload={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
        retries=3,
    )
    if r is not None and not r.ok:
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
        lines = [f"🚫 <b>آیتم‌های بلاک‌شده ({len(blocked)} مورد)</b>\n━━━━━━━━━━━━━━"]
        for idx, (item_id, info) in enumerate(blocked.items(), start=1):
            gems = clean_prismatic_list(info.get("prismatic_gems") or [])
            gems_txt = " / ".join(gems) or "بدون جم"
            price_val = info.get("price")
            price_txt = f"${float(price_val):.2f}" if price_val is not None else "نامشخص"
            lines.append(
                f"<b>{idx}.</b> <code>{html.escape(item_id[:8])}</code> — "
                f"💎 <b>{html.escape(gems_txt)}</b> — 💵 <b>{price_txt}</b>"
            )
        lines.append("\n🔓 آزادسازی: <code>/unblock کد</code>")
        return "\n".join(lines)

    matched_id = find_matching_key(arg, state) or find_matching_key(arg, blocked)
    if not matched_id:
        return f"❌ آیتمی با کد <code>{html.escape(arg)}</code> در لیست فعلی پیدا نشد."

    entry = state.get(matched_id) or blocked.get(matched_id) or {}
    gems = clean_prismatic_list(entry.get("prismatic_gems") or [])
    blocked[matched_id] = {
        "title": entry.get("title", "Fractal Horns of Inner Abysm"),
        "prismatic_gems": gems,
        "price": entry.get("price"),
    }
    save_json_dict(BLOCKED_FILE, blocked)

    gems_txt = " / ".join(gems) or "بدون جم"
    price_val = entry.get("price")
    price_txt = f"${float(price_val):.2f}" if price_val is not None else "نامشخص"
    return (
        f"🚫 <b>آیتم بلاک شد</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"🔑 کد: <code>{html.escape(matched_id[:8])}</code>\n"
        f"💎 جم: <b>{html.escape(gems_txt)}</b>\n"
        f"💵 قیمت: <b>{price_txt}</b>"
    )


def handle_unblock_command(raw_text: str, blocked: dict[str, dict]) -> str:
    parts = raw_text.strip().split()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if not arg:
        return "⚠️ لطفاً کد آیتم را وارد کنید:\n<code>/unblock کد</code>"

    matched_id = find_matching_key(arg, blocked)
    if not matched_id:
        return f"❌ کد <code>{html.escape(arg)}</code> در لیست بلاک‌ها نیست."

    info = blocked.pop(matched_id)
    save_json_dict(BLOCKED_FILE, blocked)
    gems = clean_prismatic_list(info.get("prismatic_gems") or [])
    gems_txt = " / ".join(gems) or "بدون جم"
    return f"✅ آیتم <code>{html.escape(matched_id[:8])}</code> (💎 <b>{html.escape(gems_txt)}</b>) آزاد شد."


def format_day_label(days_ago: int) -> str:
    if days_ago <= 0:
        return "امروز"
    if days_ago == 1:
        return "۱ روز پیش"
    return f"{days_ago} روز پیش"


def build_sold_chunks(sold: dict[str, dict]) -> list[str]:
    now_dt = datetime.now(timezone.utc)
    now_ts = int(now_dt.timestamp())
    seven_days_ago = now_ts - (7 * 86400)

    by_day: dict[int, list[tuple[int, str, str, float]]] = defaultdict(list)

    for _item_id, info in sold.items():
        if not isinstance(info, dict):
            continue
        ts = info.get("sold_ts")
        if not isinstance(ts, (int, float)):
            iso_str = str(info.get("sold_at") or "")
            try:
                ts = int(datetime.fromisoformat(iso_str).timestamp())
            except Exception:
                continue
        ts_int = int(ts)
        if ts_int < seven_days_ago:
            continue

        gems = clean_prismatic_list(info.get("prismatic_gems") or [])
        if not gems or any(g.lower() in EXCLUDED_GEMS for g in gems):
            continue

        price_raw = info.get("price")
        if price_raw is None:
            continue
        try:
            price_val = round(float(price_raw), 2)
        except (ValueError, TypeError):
            continue

        title = str(info.get("title") or "Fractal Horns of Inner Abysm").strip()
        gems_txt = " / ".join(gems)
        days_ago = max(0, int((now_ts - ts_int) // 86400))
        by_day[days_ago].append((ts_int, title, gems_txt, price_val))

    if not by_day:
        return ["📭 در ۷ روز گذشته هیچ آیتم Prismatic Gem فروخته‌شده‌ای ثبت نشده است."]

    header = "📉 <b>فروش‌رفته‌های ۷ روز گذشته</b>\n━━━━━━━━━━━━━━"
    chunks: list[str] = []
    current = header
    part_num = 1

    for days_ago in sorted(by_day.keys()):
        day_label = format_day_label(days_ago)
        entries = sorted(by_day[days_ago], key=lambda x: x[0], reverse=True)
        lines_txt = "\n".join(
            f"  • 💎 <b>{html.escape(gems_txt)}</b> — 💵 <b>${price_val:.2f}</b>"
            for _ts, _title, gems_txt, price_val in entries
        )
        block = f"\n🗓 <b>{html.escape(day_label)}:</b>\n{lines_txt}"

        if len(current) + len(block) > MAX_TG_LEN:
            chunks.append(current)
            part_num += 1
            current = f"📉 <b>ادامه فروش‌رفته‌ها (بخش {part_num})</b>\n━━━━━━━━━━━━━━{block}"
        else:
            current += block

    chunks.append(current)
    return chunks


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

        gems = clean_prismatic_list(entry.get("prismatic_gems") or [])
        if not gems:
            continue

        for gem_name in gems:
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

    header = f"💎 <b>لیست Prismatic Gemها (حداکثر {MAX_PER_GEM} ارزان‌ترین)</b>\n━━━━━━━━━━━━━━"
    footer = (
        "\n━━━━━━━━━━━━━━\n"
        f'🔗 <a href="{html.escape(MARKET_PAGE_URL)}">مشاهده در DMarket</a>'
    )

    chunks: list[str] = []
    current = header
    part_num = 1

    for gem_name, prices in groups:
        safe_gem = html.escape(gem_name)
        prices_inline = "  •  ".join(f"<b>${p:.2f}</b>" for p in prices)
        block = f"\n💎 <b>{safe_gem}</b>\n  {prices_inline}"

        if len(current) + len(block) + len(footer) > MAX_TG_LEN:
            chunks.append(current)
            part_num += 1
            current = f"💎 <b>ادامه لیست (بخش {part_num})</b>\n━━━━━━━━━━━━━━{block}"
        else:
            current += block

    current += footer
    chunks.append(current)
    return chunks


def send_list_to_chat(chat_id: str, groups: list[tuple[str, list[float]]]) -> None:
    for text in build_message_chunks(groups):
        send_message(chat_id, text)


def send_sold_to_chat(chat_id: str, sold: dict[str, dict]) -> None:
    for text in build_sold_chunks(sold):
        send_message(chat_id, text)


def main() -> None:
    if not BOT_TOKEN:
        return

    offset = read_int(TG_OFFSET_FILE)
    last_done_upd = read_int(LAST_UPD_FILE)

    params: dict = {"timeout": 1, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset

    resp = http_get_retry(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params=params,
        timeout=15,
        retries=3,
    )
    if resp is None:
        print("دریافت آپدیت‌های تلگرام در gem_list ناموفق بود؛ رد شدن از این چرخه.")
        return

    resp.raise_for_status()
    updates = resp.json().get("result") or []
    if not updates:
        return

    now_ts = int(time.time())
    new_updates = []
    max_id = last_done_upd or 0

    for u in updates:
        if not isinstance(u, dict):
            continue
        uid = u.get("update_id")
        if isinstance(uid, int) and uid > max_id:
            max_id = uid

        msg = u.get("message")
        if not isinstance(msg, dict):
            continue

        msg_date = msg.get("date")
        if isinstance(msg_date, int) and (now_ts - msg_date) > MAX_CMD_AGE_SEC:
            continue

        if isinstance(uid, int) and last_done_upd is not None and uid <= last_done_upd:
            continue

        new_updates.append(u)

    if max_id > 0:
        write_int(TG_OFFSET_FILE, max_id + 1)
        write_int(LAST_UPD_FILE, max_id)

    if not new_updates:
        return

    state = load_json_dict(STATE_FILE)
    blocked = load_json_dict(BLOCKED_FILE)
    sold = load_json_dict(SOLD_FILE)

    for upd in new_updates:
        msg = upd.get("message")
        if not isinstance(msg, dict):
            continue
        raw_txt = str(msg.get("text") or "").strip()
        low_txt = raw_txt.lower()
        chat_id = str(((msg.get("chat") or {}).get("id")) or "").strip()
        if not chat_id or not raw_txt:
            continue

        if low_txt in ("/list", "/start", "لیست"):
            send_list_to_chat(chat_id, build_grouped_gem_list(state, blocked))
        elif low_txt in ("/sold", "فروش رفته", "فروش‌رفته"):
            send_sold_to_chat(chat_id, sold)
        elif low_txt.startswith("/block"):
            send_message(chat_id, handle_block_command(raw_txt, state, blocked))
        elif low_txt.startswith("/unblock"):
            send_message(chat_id, handle_unblock_command(raw_txt, blocked))


if __name__ == "__main__":
    main()
