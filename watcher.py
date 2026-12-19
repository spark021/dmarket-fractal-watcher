from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
import requests

from dmarket_signing import sign_dmarket_request
from output_logger import record_output
from sale_status import is_confirmed_sale, sale_timestamp

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
CHAT_IDS = [cid.strip() for cid in os.getenv("CHAT_IDS", "").split(",") if cid.strip()]

DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")

ITEM_TITLE = os.getenv("ITEM_TITLE", "Fractal Horns of Inner Abysm").strip()
GAME_ID = os.getenv("GAME_ID", "9a92").strip()
MAX_PRICE = float(os.getenv("MAX_PRICE", "300"))
LIMIT = int(os.getenv("LIMIT", "100"))
MAX_PAGES = int(os.getenv("MAX_PAGES", "5"))

STATE_FILE = Path(os.getenv("STATE_FILE", "seen_items.json"))
BLOCKED_FILE = Path(os.getenv("BLOCKED_FILE", "blocked_items.json"))
SOLD_FILE = Path(os.getenv("SOLD_FILE", "sold_items.json"))
SOLD_LOOKBACK_DAYS = 7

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


def _should_retry_status(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def _retry_delay(response: requests.Response, attempt: int) -> float:
    if response.status_code == 429:
        retry_after = getattr(response, "headers", {}).get("Retry-After")
        if retry_after:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
    return 1.5 * (attempt + 1)


def http_get_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            response = HTTP.get(url, headers=headers, timeout=timeout)
            if _should_retry_status(response.status_code) and attempt < retries - 1:
                time.sleep(_retry_delay(response, attempt))
                continue
            return response
        except requests.RequestException as err:
            if attempt == retries - 1:
                print(f"Network error in GET ({url}): {err}")
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def http_post_retry(
    url: str,
    *,
    json_payload: dict,
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            response = HTTP.post(url, json=json_payload, timeout=timeout)
            if _should_retry_status(response.status_code) and attempt < retries - 1:
                time.sleep(_retry_delay(response, attempt))
                continue
            return response
        except requests.RequestException as err:
            if attempt == retries - 1:
                print(f"Network error in POST ({url}): {err}")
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
            resp = http_get_retry(url, headers=headers, timeout=20)
            if resp is None:
                return all_items if pages_fetched > 0 else None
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
    record_output("watcher-alert", text)
    response = http_post_retry(tg_url, json_payload=payload, timeout=20, retries=1)
    if response is None:
        return False
    if response.ok:
        time.sleep(0.25)
        return True
    print(f"خطا در ارسال پیام تلگرام ({response.status_code}): {response.text}")
    return False


def fetch_user_closed_sales(
    existing_sales: dict[str, dict] | None = None,
) -> dict[str, dict] | None:
    public_key = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
    private_key = os.getenv("DMARKET_PRIVATE_KEY", "").strip()
    if not public_key or not private_key:
        print("Verified sales unavailable: DMarket account API keys are not configured.")
        return None

    now_ts = int(datetime.now(timezone.utc).timestamp())
    cutoff_ts = now_ts - SOLD_LOOKBACK_DAYS * 86400
    sales: dict[str, dict] = {}
    if existing_sales:
        for item_id, info in existing_sales.items():
            if (
                isinstance(info, dict)
                and is_confirmed_sale(info)
                and (timestamp := sale_timestamp(info)) is not None
                and timestamp >= cutoff_ts
            ):
                sales[item_id] = dict(info)

    cursor = ""
    seen_cursors: set[str] = set()
    for _ in range(100):
        query_params = {
            "Limit": "100",
            "OrderDir": "desc",
            "OfferClosed.From": str(cutoff_ts),
            "Status": "successful",
        }
        if cursor:
            query_params["Cursor"] = cursor
        query = urlencode(query_params)
        path_and_query = f"/marketplace-api/v1/user-offers/closed?{query}"
        response = http_get_retry(
            f"{DMARKET_API_URL}{path_and_query}",
            headers=sign_dmarket_request("GET", path_and_query),
            timeout=20,
        )
        if response is None:
            return None
        try:
            response.raise_for_status()
            payload = response.json() or {}
        except (requests.RequestException, ValueError) as err:
            print(f"Failed to fetch DMarket closed sales: {err}")
            return None

        if not isinstance(payload, dict):
            print("Invalid DMarket closed-sales response format.")
            return None
        trades = payload.get("Trades") or payload.get("trades") or []
        if not isinstance(trades, list):
            print("Invalid DMarket closed-sales trade list.")
            return None
        for trade in trades:
            if not isinstance(trade, dict):
                continue
            status = str(trade.get("Status") or trade.get("status") or "").casefold()
            if status != "successful":
                continue
            offer_id = str(trade.get("OfferID") or trade.get("offerId") or "").strip()
            if not offer_id:
                continue

            prior = sales.get(offer_id) or {}
            title = trade.get("Title") or trade.get("title") or prior.get("title") or ""
            closed_at = trade.get("OfferClosedAt") or trade.get("ClosedAt") or trade.get("closedAt")
            try:
                sold_ts = int(float(closed_at))
            except (TypeError, ValueError):
                sold_ts = sale_timestamp({"sold_at": closed_at})
            if sold_ts is None:
                continue
            if sold_ts < cutoff_ts:
                continue

            price_value = trade.get("Price") or trade.get("price") or prior.get("price")
            if isinstance(price_value, dict):
                price_value = (
                    price_value.get("Amount")
                    or price_value.get("amount")
                    or price_value.get("USD")
                    or price_value.get("usd")
                )
            try:
                price = round(float(price_value), 2) if price_value is not None else None
            except (TypeError, ValueError):
                price = None

            sales[offer_id] = {
                **prior,
                "title": str(title),
                "price": price,
                "sold_ts": sold_ts,
                "sold_at": datetime.fromtimestamp(sold_ts, timezone.utc).isoformat(),
                "sale_status": "sold",
                "sale_confirmed": True,
                "sale_source": "dmarket-user-closed-offers",
            }

        next_cursor = str(payload.get("Cursor") or payload.get("cursor") or "").strip()
        if not next_cursor or next_cursor == cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    return sales


def update_sold_items(
    seen_items: dict[str, dict],
    active_ids: set[str],
    sold_items: dict[str, dict],
) -> None:
    now_ts = int(datetime.now(timezone.utc).timestamp())
    seven_days_ago = now_ts - (7 * 86400)
    recent_sales: dict[str, dict] = {}

    for item_id, info in sold_items.items():
        if not isinstance(info, dict):
            continue
        ts = sale_timestamp(info)
        if ts is None or ts < seven_days_ago:
            continue
        if is_confirmed_sale(info):
            recent_info = dict(info)
            recent_info["sold_ts"] = ts
            recent_sales[item_id] = recent_info
        else:
            recent_sales[item_id] = info

    if recent_sales != sold_items:
        sold_items.clear()
        sold_items.update(recent_sales)
        save_json_dict(SOLD_FILE, recent_sales)


def main() -> None:
    seen_items = load_json_dict(STATE_FILE)
    blocked_items = load_json_dict(BLOCKED_FILE)
    sold_items = load_json_dict(SOLD_FILE)

    current_items = fetch_offers()
    if current_items is None:
        record_output("watcher", "اسکن بازار ناموفق بود؛ داده‌های قبلی حفظ شدند.")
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

    record_output(
        "watcher",
        f"تعداد آیتم‌های فعال: {len(current_items)} | "
        f"تعداد پیام هشدار ارسال‌شده: {sent_count}",
    )
    save_json_dict(STATE_FILE, current_items)


if __name__ == "__main__":
    main()
