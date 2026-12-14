from datetime import datetime, timezone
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
GAME_ID = os.getenv("GAME_ID", "9a92").strip()
MAX_PRICE = float(os.getenv("MAX_PRICE", "300"))
LIMIT = int(os.getenv("LIMIT", "100"))
MAX_PAGES = int(os.getenv("MAX_PAGES", "5"))

STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
BLOCKED_FILE = Path(os.getenv("BLOCKED_FILE", "blocked_items.json"))
SOLD_FILE = Path(os.getenv("SOLD_FILE", "sold_items.json"))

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

HTTP = requests.Session()


def is_valid_prismatic_gem(name: str) -> bool:
    s = str(name or "").strip()
    if not s or len(s) < 2 or len(s) > 45:
        return False
    if ":" in s or s.isdigit() or s.startswith("http") or s.startswith("#"):
        return False
    low = s.lower()
    if low == ITEM_TITLE.lower() or low in NON_PRISMATIC_EXACT:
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


def collect_prismatic_candidates(obj: object, out: list[str], depth: int = 0) -> None:
    if depth > 6 or obj is None:
        return
    if isinstance(obj, str):
        s = obj.strip()
        if s:
            out.append(s)
    elif isinstance(obj, list):
        for item in obj:
            collect_prismatic_candidates(item, out, depth + 1)
    elif isinstance(obj, dict):
        obj_type = str(obj.get("type") or obj.get("category") or obj.get("name") or "").lower()
        if any(bad in obj_type for bad in ("autograph", "inscribed", "kinetic", "ethereal", "spectator")):
            return
        for k, v in obj.items():
            kl = str(k).lower()
            if any(w in kl for w in ("prismatic", "gem", "paint", "effect", "name", "title", "value")):
                collect_prismatic_candidates(v, out, depth + 1)


def extract_gems(offer: dict) -> list[str]:
    raw_vals: list[str] = []
    for section_key in ("dota2", "extra", "attributes"):
        section = offer.get(section_key)
        if section is not None:
            collect_prismatic_candidates(section, raw_vals)
    return clean_prismatic_list(raw_vals)


def extract_id(offer: dict) -> str:
    for k in ("offerId", "id", "itemId", "assetId"):
        v = offer.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def extract_price_usd(offer: dict) -> float | None:
    if offer.get("priceCents") is not None:
        try:
            return round(float(offer["priceCents"]) / 100.0, 2)
        except (ValueError, TypeError):
            pass

    price_obj = offer.get("price")
    if isinstance(price_obj, dict):
        raw = (
            price_obj.get("USD")
            or price_obj.get("amount")
            or price_obj.get("usd")
            or price_obj.get("value")
        )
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


def parse_offers_list(offers: list, target_dict: dict[str, dict]) -> None:
    for obj in offers:
        if not isinstance(obj, dict):
            continue

        offer_id = extract_id(obj)
        if not offer_id:
            continue

        title = str(obj.get("title") or obj.get("name") or ITEM_TITLE).strip()
        price = extract_price_usd(obj)
        if price is None or price > MAX_PRICE:
            continue

        gems = extract_gems(obj)
        target_dict[offer_id] = {
            "title": title,
            "prismatic_gems": gems,
            "price": price,
        }


def fetch_offers() -> dict[str, dict] | None:
    encoded_title = requests.utils.quote(ITEM_TITLE)
    all_items: dict[str, dict] = {}
    page_token = ""
    raw_total = 0
    pages_fetched = 0

    for _ in range(MAX_PAGES):
        encoded_token = requests.utils.quote(page_token)
        path_and_query = (
            f"/exchange/v1/market/items/v2"
            f"?title={encoded_title}"
            f"&orderBy=updated&orderDir=desc"
            f"&isLoggedIn=false"
            f"&gameId={GAME_ID}"
            f"&pageSize={LIMIT}"
            f"&side=market&currency=USD&platform=browser"
            f"&pageToken={encoded_token}"
        )

        url = f"{DMARKET_API_URL}{path_and_query}"
        headers = sign_dmarket_request("GET", path_and_query)
        try:
            resp = HTTP.get(url, headers=headers, timeout=20)
            resp.raise_for_status()
            data = resp.json() or {}
        except requests.HTTPError as err:
            print(f"خطای HTTP در /exchange/v1/market/items/v2: {err}")
            return all_items if pages_fetched > 0 else None
        except Exception as err:
            print(f"خطا در دریافت آفرها: {err}")
            return all_items if pages_fetched > 0 else None

        pages_fetched += 1
        offers = data.get("offers") or data.get("objects") or data.get("items") or []
        if not isinstance(offers, list) or not offers:
            break

        total_field = data.get("total")
        if isinstance(total_field, dict):
            raw_total = int(total_field.get("items") or len(offers))
        elif isinstance(total_field, (int, float)):
            raw_total = int(total_field)

        parse_offers_list(offers, all_items)

        next_token = str(data.get("pageToken") or "").strip()
        if not next_token or next_token == page_token or len(offers) < LIMIT:
            break
        page_token = next_token

    print(
        f"تعداد صفحات دریافت‌شده: {pages_fetched} | "
        f"آفرهای معتبر در بازه قیمت: {len(all_items)} (total: {raw_total})"
    )
    return all_items


def send_telegram_alert(chat_id: str, item_id: str, item_info: dict) -> bool:
    if not BOT_TOKEN:
        return False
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

    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    tg_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    for attempt in range(1, 4):
        try:
            r = HTTP.post(tg_url, json=payload, timeout=20)
            if r.ok:
                time.sleep(0.25)
                return True
            print(f"خطا در ارسال پیام تلگرام ({r.status_code}): {r.text}")
            if r.status_code < 500:
                return False
        except requests.RequestException as err:
            print(f"خطای شبکه در ارسال پیام تلگرام (تلاش {attempt}/3): {err}")
        time.sleep(1.5 * attempt)

    return False


def update_sold_items(
    seen_items: dict[str, dict],
    active_ids: set[str],
    sold_items: dict[str, dict],
) -> None:
    now_dt = datetime.now(timezone.utc)
    now_ts = int(now_dt.timestamp())
    now_iso = now_dt.isoformat()
    seven_days_ago = now_ts - (7 * 86400)

    removed_count = 0
    for item_id, prev_info in seen_items.items():
        if item_id in active_ids:
            continue
        gems = clean_prismatic_list(prev_info.get("prismatic_gems") or [])
        if not gems:
            continue
        if any(g.lower() in EXCLUDED_GEMS for g in gems):
            continue

        sold_items[item_id] = {
            "title": str(prev_info.get("title") or ITEM_TITLE),
            "prismatic_gems": gems,
            "price": prev_info.get("price"),
            "sold_at": now_iso,
            "sold_ts": now_ts,
        }
        removed_count += 1

    relisted_ids = [k for k in sold_items if k in active_ids]
    for k in relisted_ids:
        sold_items.pop(k, None)

    pruned_sold: dict[str, dict] = {}
    for k, info in sold_items.items():
        if not isinstance(info, dict):
            continue
        ts = info.get("sold_ts")
        if not isinstance(ts, (int, float)):
            iso_str = str(info.get("sold_at") or "")
            try:
                ts = int(datetime.fromisoformat(iso_str).timestamp())
            except Exception:
                ts = now_ts
            info["sold_ts"] = ts
        if ts >= seven_days_ago:
            pruned_sold[k] = info

    if removed_count > 0 or relisted_ids or len(pruned_sold) != len(sold_items):
        save_json_dict(SOLD_FILE, pruned_sold)
    if removed_count > 0:
        print(f"{removed_count} آیتم با Prismatic Gem در تاریخچه ۷ روزه ثبت شد.")


def main() -> None:
    seen_items = load_json_dict(STATE_FILE)
    blocked_items = load_json_dict(BLOCKED_FILE)
    sold_items = load_json_dict(SOLD_FILE)

    current_items = fetch_offers()
    if current_items is None:
        return

    active_ids = set(current_items.keys())
    update_sold_items(seen_items, active_ids, sold_items)

    if blocked_items:
        cleaned_blocked = {k: v for k, v in blocked_items.items() if k in active_ids}
        if len(cleaned_blocked) != len(blocked_items):
            blocked_items = cleaned_blocked
            save_json_dict(BLOCKED_FILE, blocked_items)

    sent_count = 0
    for item_id, info in current_items.items():
        if item_id in blocked_items:
            continue

        gems = info.get("prismatic_gems") or []
        if not gems:
            continue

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
                if send_telegram_alert(cid, item_id, info):
                    sent_count += 1

    print(f"تعداد آیتم‌های فعال: {len(current_items)} | تعداد پیام هشدار ارسال‌شده: {sent_count}")
    save_json_dict(STATE_FILE, current_items)


if __name__ == "__main__":
    main()
