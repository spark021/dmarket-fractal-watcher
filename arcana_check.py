import html
import json
import math
import os
import time
from decimal import Decimal, ROUND_HALF_UP
import requests

from dmarket_signing import sign_dmarket_request
from output_logger import record_output

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")
GAME_ID = os.getenv("GAME_ID", "9a92").strip()

FEE_RATE = 0.05  # ۵ درصد کارمزد فروش در DMarket
MIN_VALID_ARCANA_PRICE = 5.0
ARCANA_PRICE_OUTLIER_Z = 3.5
ARCANA_MARKET_PAGE_SIZE = 100
ARCANA_MAX_MARKET_PAGES = 100
ARCANA_MARKET_PAGE_DELAY_SEC = 0.25

ARCANA_ITEMS = [
    "Fractal Horns of Inner Abysm",
    "Demon Eater",
    "Blades of Voth Domosh",
    "Swine of the Sunken Galley",
    "Tempest Helm of the Thundergod",
    "Frost Avalanche",
    "Manifold Paradox",
    "Great Sage's Reckoning",
    "Bladeform Legacy",
    "Fiery Soul of the Slayer",
    "The Magus Cypher",
    "Feast of Abscession",
    "Flockheart's Gamble",
    "Compass of the Rising Gale",
    "One True King",
    "Claszian Apostasy",
    "Crown of the Fall",
]

HTTP = requests.Session()


def _should_retry_status(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def http_get_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict | None = None,
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            resp = HTTP.get(url, headers=headers, params=params, timeout=timeout)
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
    headers: dict[str, str] | None = None,
    data: str | None = None,
    json_payload: dict | None = None,
    timeout: int = 20,
    retries: int = 3,
) -> requests.Response | None:
    for attempt in range(retries):
        try:
            if json_payload is not None:
                resp = HTTP.post(url, headers=headers, json=json_payload, timeout=timeout)
            else:
                resp = HTTP.post(url, headers=headers, data=data, timeout=timeout)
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


def cents_to_usd(raw_val: object) -> float | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, dict):
        raw_val = (
            raw_val.get("Amount")
            or raw_val.get("amount")
            or raw_val.get("USD")
            or raw_val.get("usd")
            or raw_val.get("value")
        )
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
        if val <= 0:
            return None
        return round(val / 100.0, 2)
    except (ValueError, TypeError):
        return None


def parse_offer_price_usd(obj: dict) -> float | None:
    if obj.get("priceCents") is not None:
        try:
            c = float(obj["priceCents"])
            if c > 0:
                return round(c / 100.0, 2)
        except (ValueError, TypeError):
            pass

    raw_price = obj.get("price")
    if isinstance(raw_price, dict):
        val = (
            raw_price.get("USD")
            or raw_price.get("usd")
            or raw_price.get("amount")
            or raw_price.get("Amount")
            or raw_price.get("value")
        )
        if val is not None:
            try:
                f = float(val)
                if f > 0:
                    return round(f / 100.0 if f > 5000 else f, 2)
            except (ValueError, TypeError):
                pass
    elif raw_price is not None:
        try:
            f = float(raw_price)
            if f > 0:
                return round(f / 100.0 if f > 5000 else f, 2)
        except (ValueError, TypeError):
            pass
    return None


def is_trade_locked(obj: dict) -> bool:
    attrs = obj.get("attributes") if isinstance(obj.get("attributes"), dict) else {}
    extra = obj.get("extra") if isinstance(obj.get("extra"), dict) else {}
    dota2 = obj.get("dota2") if isinstance(obj.get("dota2"), dict) else {}

    for container in (attrs, extra, dota2, obj):
        for key in ("tradable", "isTradable"):
            value = container.get(key)
            if isinstance(value, bool):
                return not value
            if isinstance(value, int) and value in (0, 1):
                return value == 0
            if isinstance(value, str) and value.strip().lower() in ("true", "false"):
                return value.strip().lower() == "false"
        for key in ("isTradeLocked", "tradeLocked"):
            value = container.get(key)
            if isinstance(value, bool) and value:
                return True
            if isinstance(value, str) and value.strip().lower() in ("true", "locked"):
                return True

    for container in (attrs, extra, dota2, obj):
        for k in ("tradeLockDuration", "tradeLock", "tradeLockDays"):
            value = container.get(k)
            if isinstance(value, dict):
                if value.get("isLocked") is True or value.get("locked") is True:
                    return True
                value = next(
                    (value[name] for name in ("duration", "days", "seconds", "value") if name in value),
                    None,
                )
            if isinstance(value, (int, float)) and value > 0:
                return True
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized in ("true", "locked"):
                    return True
                try:
                    if float(normalized.rstrip("s")) > 0:
                        return True
                except ValueError:
                    numeric_prefix = normalized.split(" ", 1)[0].rstrip("d")
                    try:
                        if float(numeric_prefix) > 0:
                            return True
                    except ValueError:
                        continue

    return False


def _normalized_title(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def is_matching_arcana_offer(obj: dict, title: str) -> bool:
    offer_title = obj.get("title") or obj.get("name")
    return bool(offer_title) and _normalized_title(offer_title) == _normalized_title(title)


def filter_low_price_outliers(prices: list[float]) -> list[float]:
    if len(prices) < 4:
        return prices

    log_prices = sorted(math.log(price) for price in prices if price > 0)
    if len(log_prices) < 4:
        return prices

    def median(values: list[float]) -> float:
        middle = len(values) // 2
        if len(values) % 2:
            return values[middle]
        return (values[middle - 1] + values[middle]) / 2

    center = median(log_prices)
    deviations = [abs(value - center) for value in log_prices]
    mad = median(sorted(deviations))
    if mad == 0:
        lower_bound = center
    else:
        lower_bound = center - ARCANA_PRICE_OUTLIER_Z * mad / 0.6745
    return [price for price in prices if price > 0 and math.log(price) >= lower_bound]


def _minimum_prices(offers: list, title: str) -> tuple[float | None, float | None]:
    by_lock_status: dict[bool, list[float]] = {True: [], False: []}
    for obj in offers:
        if not isinstance(obj, dict) or not is_matching_arcana_offer(obj, title):
            continue
        price = parse_offer_price_usd(obj)
        if price is not None and price >= MIN_VALID_ARCANA_PRICE:
            by_lock_status[is_trade_locked(obj)].append(price)

    minima: dict[bool, float | None] = {}
    for locked, prices in by_lock_status.items():
        filtered_prices = filter_low_price_outliers(prices)
        minima[locked] = min(filtered_prices) if filtered_prices else None
    return minima[True], minima[False]


def fetch_lowest_sell_prices(title: str) -> tuple[float | None, float | None]:
    by_lock_status: dict[bool, list[float]] = {True: [], False: []}
    page_token = ""
    seen_tokens: set[str] = set()

    for _ in range(ARCANA_MAX_MARKET_PAGES):
        path_and_query = (
            "/exchange/v1/market/items/v2"
            f"?title={requests.utils.quote(title, safe='')}"
            "&orderBy=price&orderDir=asc"
            "&isLoggedIn=false"
            f"&gameId={GAME_ID}"
            f"&pageSize={ARCANA_MARKET_PAGE_SIZE}"
            "&side=market&currency=USD&platform=browser"
            f"&pageToken={requests.utils.quote(page_token, safe='')}"
        )
        try:
            response = http_get_retry(
                f"{DMARKET_API_URL}{path_and_query}",
                headers=sign_dmarket_request("GET", path_and_query),
                timeout=20,
            )
            if response is None:
                break
            response.raise_for_status()
            data = response.json() or {}
            if not isinstance(data, dict):
                print(f"Invalid DMarket offer response for {title}.")
                break
            offers = data.get("offers") or data.get("objects") or data.get("items") or []
            if not isinstance(offers, list) or not offers:
                break

            for offer in offers:
                if not isinstance(offer, dict) or not is_matching_arcana_offer(offer, title):
                    continue
                price = parse_offer_price_usd(offer)
                if price is not None and price >= MIN_VALID_ARCANA_PRICE:
                    by_lock_status[is_trade_locked(offer)].append(price)

            next_token = str(data.get("pageToken") or "").strip()
            if not next_token or next_token == page_token or next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            page_token = next_token
            time.sleep(ARCANA_MARKET_PAGE_DELAY_SEC)
        except (requests.RequestException, ValueError, TypeError, AttributeError) as err:
            print(f"Failed to fetch/process offers for {title}: {err}")
            break

    return (
        min(filter_low_price_outliers(by_lock_status[True])) if by_lock_status[True] else None,
        min(filter_low_price_outliers(by_lock_status[False])) if by_lock_status[False] else None,
    )


def fetch_all_highest_targets(titles: list[str]) -> dict[str, float | None]:
    result: dict[str, float | None] = {t: None for t in titles}

    agg_path = "/marketplace-api/v1/aggregated-prices"
    payload_obj = {
        "filter": {
            "game": GAME_ID,
            "titles": titles,
        },
        "limit": "100",
    }
    body_str = json.dumps(payload_obj, separators=(",", ":"))
    headers = sign_dmarket_request("POST", agg_path, body=body_str, is_json=True)
    try:
        resp = http_post_retry(
            f"{DMARKET_API_URL}{agg_path}",
            data=body_str,
            headers=headers,
            timeout=20,
        )
        if resp is not None and resp.ok:
            data = resp.json() or {}
            for row in data.get("aggregatedPrices") or []:
                if not isinstance(row, dict):
                    continue
                t_name = _normalized_title(row.get("title"))
                best_order = cents_to_usd(row.get("orderBestPrice"))
                matched_title = next(
                    (title for title in result if _normalized_title(title) == t_name),
                    None,
                )
                if matched_title is not None and best_order is not None and best_order >= MIN_VALID_ARCANA_PRICE:
                    result[matched_title] = best_order
    except Exception as err:
        print(f"خطا در aggregated-prices: {err}")

    for title in titles:
        if result[title] is not None:
            continue
        decoded_path = f"/marketplace-api/v1/targets-by-title/{GAME_ID}/{title}"
        encoded_path = f"/marketplace-api/v1/targets-by-title/{GAME_ID}/{requests.utils.quote(title, safe='')}"
        headers = sign_dmarket_request("GET", decoded_path)
        try:
            resp = http_get_retry(f"{DMARKET_API_URL}{encoded_path}", headers=headers, timeout=20)
            if resp is None or not resp.ok:
                continue
            data = resp.json() or {}
            orders = data.get("orders") or []
            prices = [cents_to_usd(o.get("price")) for o in orders if isinstance(o, dict)]
            valid_prices = [p for p in prices if p is not None and p >= MIN_VALID_ARCANA_PRICE]
            if valid_prices:
                result[title] = max(valid_prices)
        except Exception as err:
            print(f"خطا در targets-by-title برای {title}: {err}")
        time.sleep(0.15)

    return result


def calc_profit(
    target_price: float | None,
    listing_price: float | None,
) -> tuple[float | None, float | None]:
    if (
        target_price is None
        or listing_price is None
        or target_price <= 0
        or listing_price <= 0
    ):
        return None, None
    cents = Decimal("0.01")
    net_payout = (
        Decimal(str(target_price)) * (Decimal("1") - Decimal(str(FEE_RATE)))
    ).quantize(cents, rounding=ROUND_HALF_UP)
    profit_usd = (net_payout - Decimal(str(listing_price))).quantize(
        cents,
        rounding=ROUND_HALF_UP,
    )
    profit_pct = (
        profit_usd / Decimal(str(listing_price)) * Decimal("100")
    ).quantize(cents, rounding=ROUND_HALF_UP)
    return float(profit_usd), float(profit_pct)


def fmt_usd_signed(val: float | None) -> str:
    if val is None:
        return "نامشخص"
    if val < 0:
        return f"-${abs(val):.2f}"
    return f"+${val:.2f}"


def fmt_pct_signed(val: float | None) -> str:
    if val is None:
        return "نامشخص"
    if val < 0:
        return f"{val:.2f}%"
    return f"+{val:.2f}%"


def sort_key_desc(row: dict) -> tuple[float, float, float]:
    locked = row["min_locked"] if row["min_locked"] is not None else -1.0
    unlocked = row["min_unlocked"] if row["min_unlocked"] is not None else -1.0
    target = row["max_target"] if row["max_target"] is not None else -1.0
    primary = max(locked, unlocked, target)
    return (primary, locked, unlocked)


def build_arcana_report() -> str:
    targets_map = fetch_all_highest_targets(ARCANA_ITEMS)
    rows: list[dict] = []

    for title in ARCANA_ITEMS:
        min_locked, min_unlocked = fetch_lowest_sell_prices(title)
        max_target = targets_map.get(title)

        p_locked_usd, p_locked_pct = calc_profit(max_target, min_locked)
        p_unlocked_usd, p_unlocked_pct = calc_profit(max_target, min_unlocked)

        rows.append({
            "title": title,
            "min_locked": min_locked,
            "min_unlocked": min_unlocked,
            "max_target": max_target,
            "p_locked_usd": p_locked_usd,
            "p_locked_pct": p_locked_pct,
            "p_unlocked_usd": p_unlocked_usd,
            "p_unlocked_pct": p_unlocked_pct,
        })
        time.sleep(0.15)

    rows.sort(key=sort_key_desc, reverse=True)

    lines = [
        "⚔️ <b>بررسی Arcanaها (خرید از Listing و فروش به Target)</b>",
        "ℹ️ سود خالص = Target × ۹۵٪ − قیمت Listing؛ درصد سود نسبت به قیمت خرید است.",
        "━━━━━━━━━━━━━━",
    ]

    for r in rows:
        target_txt = f"${r['max_target']:.2f}" if r["max_target"] is not None else "نامشخص"
        locked_txt = f"${r['min_locked']:.2f}" if r["min_locked"] is not None else "—"
        unlocked_txt = f"${r['min_unlocked']:.2f}" if r["min_unlocked"] is not None else "—"

        lines.append(
            f"\n🔹 <b>{html.escape(r['title'])}</b>\n"
            f"  🎯 بالاترین Target: <b>{target_txt}</b>\n"
            f"  🔒 با Trade Lock: <b>{locked_txt}</b> | سود: <b>{fmt_usd_signed(r['p_locked_usd'])} ({fmt_pct_signed(r['p_locked_pct'])})</b>\n"
            f"  🔓 بدون Trade Lock: <b>{unlocked_txt}</b> | سود: <b>{fmt_usd_signed(r['p_unlocked_usd'])} ({fmt_pct_signed(r['p_unlocked_pct'])})</b>"
        )

    return "\n".join(lines)


def send_message(chat_id: str, text: str, command: str = "/arcana") -> None:
    record_output(command, text)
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
        timeout=20,
        retries=1,
    )
    if r is not None:
        r.raise_for_status()


def main() -> None:
    from telegram_dispatcher import main as dispatch_telegram_updates

    dispatch_telegram_updates()


if __name__ == "__main__":
    main()
