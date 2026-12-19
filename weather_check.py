import html
import json
import os
import time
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

WEATHER_ITEMS = [
    "Genuine Weather Rain",
    "Genuine Weather Ash",
    "Genuine Weather Moonbeam",
    "Genuine Weather Spring",
    "Genuine Weather Harvest",
    "Genuine Weather Sirocco",
    "Genuine Weather Pestilence",
    "Genuine Weather Aurora",
    "Genuine Weather Snow",
]

HTTP = requests.Session()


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
        val = raw_price.get("USD") or raw_price.get("amount") or raw_price.get("Amount")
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
        if "tradable" in container and isinstance(container["tradable"], bool):
            return not container["tradable"]
        if "isTradable" in container and isinstance(container["isTradable"], bool):
            return not container["isTradable"]

    for container in (attrs, extra, dota2, obj):
        for k in ("tradeLockDuration", "tradeLock", "tradeLockDays"):
            if k in container and container[k] is not None:
                v = container[k]
                if isinstance(v, (int, float)) and v > 0:
                    return True
                if isinstance(v, str) and v.strip() not in ("", "0", "0s", "null", "None", "false", "False"):
                    return True

    return False


def fetch_lowest_sell_prices(title: str) -> tuple[float | None, float | None]:
    min_locked: float | None = None
    min_unlocked: float | None = None

    decoded_v2 = (
        f"/marketplace-api/v2/offers"
        f"?gameId={GAME_ID}"
        f"&title={title}"
        f"&orderBy=price"
        f"&orderDir=asc"
        f"&limit=100"
    )
    encoded_v2 = (
        f"{DMARKET_API_URL}/marketplace-api/v2/offers"
        f"?gameId={GAME_ID}"
        f"&title={requests.utils.quote(title)}"
        f"&orderBy=price"
        f"&orderDir=asc"
        f"&limit=100"
    )
    try:
        resp = http_get_retry(encoded_v2, headers=sign_dmarket_request("GET", decoded_v2), timeout=20)
        if resp is not None and resp.ok:
            data = resp.json() or {}
            for obj in data.get("items") or []:
                if not isinstance(obj, dict):
                    continue
                price = parse_offer_price_usd(obj)
                if price is None:
                    continue
                if is_trade_locked(obj):
                    if min_locked is None or price < min_locked:
                        min_locked = price
                else:
                    if min_unlocked is None or price < min_unlocked:
                        min_unlocked = price
    except Exception as err:
        print(f"خطا در v2/offers برای {title}: {err}")

    if min_locked is not None or min_unlocked is not None:
        return min_locked, min_unlocked

    encoded_title = requests.utils.quote(title)
    path_v1 = (
        f"/exchange/v1/market/items/v2"
        f"?title={encoded_title}"
        f"&orderBy=price&orderDir=asc"
        f"&isLoggedIn=false"
        f"&gameId={GAME_ID}"
        f"&pageSize=100"
        f"&side=market&currency=USD&platform=browser"
    )
    try:
        resp = http_get_retry(
            f"{DMARKET_API_URL}{path_v1}",
            headers=sign_dmarket_request("GET", path_v1),
            timeout=20,
        )
        if resp is not None and resp.ok:
            data = resp.json() or {}
            offers = data.get("offers") or data.get("objects") or data.get("items") or []
            for obj in offers:
                if not isinstance(obj, dict):
                    continue
                price = parse_offer_price_usd(obj)
                if price is None:
                    continue
                if is_trade_locked(obj):
                    if min_locked is None or price < min_locked:
                        min_locked = price
                else:
                    if min_unlocked is None or price < min_unlocked:
                        min_unlocked = price
    except Exception as err:
        print(f"خطا در market/items/v2 برای {title}: {err}")

    return min_locked, min_unlocked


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
                t_name = " ".join(str(row.get("title") or "").split()).casefold()
                best_order = cents_to_usd(row.get("orderBestPrice"))
                matched_title = next(
                    (title for title in result if " ".join(title.split()).casefold() == t_name),
                    None,
                )
                if matched_title is not None and best_order is not None:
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
            valid_prices = [p for p in prices if p is not None]
            if valid_prices:
                result[title] = max(valid_prices)
        except Exception as err:
            print(f"خطا در targets-by-title برای {title}: {err}")
        time.sleep(0.15)

    return result


def calc_profit(target_price: float | None, sell_price: float | None) -> tuple[float | None, float | None]:
    if target_price is None or sell_price is None or target_price <= 0:
        return None, None
    net_payout = sell_price * (1.0 - FEE_RATE)
    profit_usd = round(net_payout - target_price, 2)
    profit_pct = round(((net_payout - target_price) / target_price) * 100.0, 2)
    return profit_usd, profit_pct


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


def build_weather_report() -> str:
    targets_map = fetch_all_highest_targets(WEATHER_ITEMS)
    rows: list[dict] = []

    for title in WEATHER_ITEMS:
        short_name = title.replace("Genuine Weather ", "")
        min_locked, min_unlocked = fetch_lowest_sell_prices(title)
        max_target = targets_map.get(title)

        p_locked_usd, p_locked_pct = calc_profit(max_target, min_locked)
        p_unlocked_usd, p_unlocked_pct = calc_profit(max_target, min_unlocked)

        rows.append({
            "short_name": short_name,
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
        "🌦 <b>بررسی Weatherها (از گران‌ترین به ارزان‌ترین | کارمزد ۵٪)</b>",
        "━━━━━━━━━━━━━━",
    ]

    for r in rows:
        target_txt = f"${r['max_target']:.2f}" if r["max_target"] is not None else "نامشخص"
        locked_txt = f"${r['min_locked']:.2f}" if r["min_locked"] is not None else "—"
        unlocked_txt = f"${r['min_unlocked']:.2f}" if r["min_unlocked"] is not None else "—"

        lines.append(
            f"\n🔹 <b>{html.escape(r['short_name'])}</b>\n"
            f"  🎯 بالاترین Target: <b>{target_txt}</b>\n"
            f"  🔒 با Trade Lock: <b>{locked_txt}</b> | سود: <b>{fmt_usd_signed(r['p_locked_usd'])} ({fmt_pct_signed(r['p_locked_pct'])})</b>\n"
            f"  🔓 بدون Trade Lock: <b>{unlocked_txt}</b> | سود: <b>{fmt_usd_signed(r['p_unlocked_usd'])} ({fmt_pct_signed(r['p_unlocked_pct'])})</b>"
        )

    return "\n".join(lines)


def send_message(chat_id: str, text: str, command: str = "/weather") -> None:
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
