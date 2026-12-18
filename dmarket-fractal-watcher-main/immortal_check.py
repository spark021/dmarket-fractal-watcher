import html
import os

import requests

import watcher
from dmarket_signing import sign_dmarket_request

DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")
GAME_ID = os.getenv("GAME_ID", "9a92").strip()
MAX_PRICE = float(os.getenv("MAX_PRICE", "300"))
MAX_REPORT_LENGTH = 3500


def _offer_rarity(offer: dict) -> str | None:
    for container_name in ("attributes", "extra", "dota2"):
        container = offer.get(container_name)
        if not isinstance(container, dict):
            continue
        for key in ("rarity", "rarityName"):
            value = container.get(key)
            if isinstance(value, dict):
                value = value.get("name") or value.get("value")
            if value is not None and str(value).strip():
                return str(value).strip().casefold()

    for key in ("rarity", "rarityName"):
        value = offer.get(key)
        if isinstance(value, dict):
            value = value.get("name") or value.get("value")
        if value is not None and str(value).strip():
            return str(value).strip().casefold()
    return None


def group_immortal_offers(offers: list[dict]) -> list[tuple[str, list[float]]]:
    grouped: dict[str, tuple[str, list[float]]] = {}
    for offer in offers:
        if not isinstance(offer, dict):
            continue
        rarity = _offer_rarity(offer)
        if rarity is not None and rarity != "immortal":
            continue

        title = " ".join(str(offer.get("title") or offer.get("name") or "").split())
        price = watcher.extract_price_usd(offer)
        if not title or price is None or price <= 0 or price > MAX_PRICE:
            continue

        key = title.casefold()
        if key not in grouped:
            grouped[key] = (title, [])
        grouped[key][1].append(price)

    result = []
    for title, prices in grouped.values():
        prices.sort()
        result.append((title, prices[:3]))
    result.sort(key=lambda row: (row[1][0], row[0].casefold()))
    return result


def fetch_immortal_offers() -> list[dict] | None:
    offers_by_id: dict[str, dict] = {}
    page_token = ""
    pages_fetched = 0

    for _ in range(watcher.MAX_PAGES):
        encoded_token = requests.utils.quote(page_token)
        path_and_query = (
            "/exchange/v1/market/items/v2"
            f"?title=&orderBy=price&orderDir=asc"
            f"&isLoggedIn=false&gameId={GAME_ID}"
            f"&pageSize={watcher.LIMIT}"
            "&side=market&currency=USD&platform=browser"
            "&treeFilters=rarity%5B%5D=immortal"
            f"&pageToken={encoded_token}"
        )
        response = watcher.http_get_retry(
            f"{DMARKET_API_URL}{path_and_query}",
            headers=sign_dmarket_request("GET", path_and_query),
            timeout=20,
        )
        if response is None:
            return list(offers_by_id.values()) if pages_fetched else None

        try:
            response.raise_for_status()
            data = response.json() or {}
        except (requests.RequestException, ValueError) as err:
            print(f"خطا در دریافت آیتم‌های Immortal از DMarket: {err}")
            return list(offers_by_id.values()) if pages_fetched else None

        if not isinstance(data, dict):
            print("پاسخ DMarket برای آیتم‌های Immortal قالب معتبری ندارد.")
            return list(offers_by_id.values()) if pages_fetched else None

        pages_fetched += 1
        page_offers = data.get("offers") or data.get("objects") or data.get("items") or []
        if not isinstance(page_offers, list) or not page_offers:
            break
        for offer in page_offers:
            if isinstance(offer, dict):
                offer_id = watcher.extract_id(offer)
                if offer_id:
                    offers_by_id[offer_id] = offer

        next_token = str(data.get("pageToken") or "").strip()
        if not next_token or next_token == page_token or len(page_offers) < watcher.LIMIT:
            break
        page_token = next_token

    return list(offers_by_id.values())


def build_immortal_reports() -> list[str]:
    offers = fetch_immortal_offers()
    if offers is None:
        return ["❌ دریافت فهرست Immortal از DMarket ناموفق بود."]

    groups = group_immortal_offers(offers)
    if not groups:
        return [f"📭 آیتم Immortal زیر سقف ${MAX_PRICE:.2f} پیدا نشد."]

    header = f"✨ <b>آیتم‌های Immortal (تا ${MAX_PRICE:.2f})</b>"
    reports: list[str] = []
    current = header
    for title, prices in groups:
        prices_text = " • ".join(f"<b>${price:.2f}</b>" for price in prices)
        line = f"\n<b>{html.escape(title)}</b> — {prices_text}"
        if len(current) + len(line) > MAX_REPORT_LENGTH:
            reports.append(current)
            current = f"✨ <b>ادامه Immortal</b>{line}"
        else:
            current += line
    reports.append(current)
    return reports
