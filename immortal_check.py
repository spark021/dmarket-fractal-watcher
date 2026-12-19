import html
import os
from dataclasses import dataclass
import time

import requests

import watcher
from dmarket_signing import sign_dmarket_request

DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")
GAME_ID = os.getenv("GAME_ID", "9a92").strip()
MAX_PRICE = float(os.getenv("MAX_PRICE", "300"))
MAX_REPORT_LENGTH = 3500
MAX_PAGES = int(os.getenv("IMMORTAL_MAX_PAGES", "100"))
PAGE_DELAY_SEC = 0.5


@dataclass
class ImmortalScan:
    offers: list[dict] | None
    complete: bool
    pages_fetched: int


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


def fetch_immortal_offers() -> ImmortalScan:
    offers_by_id: dict[str, dict] = {}
    page_token = ""
    pages_fetched = 0
    seen_tokens: set[str] = set()
    complete = False
    previous_page_max: float | None = None

    for _ in range(MAX_PAGES):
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
            return ImmortalScan(list(offers_by_id.values()) if pages_fetched else None, False, pages_fetched)

        try:
            response.raise_for_status()
            data = response.json() or {}
        except (requests.RequestException, ValueError) as err:
            print(f"Failed to fetch DMarket Immortal offers: {err}")
            return ImmortalScan(list(offers_by_id.values()) if pages_fetched else None, False, pages_fetched)

        if not isinstance(data, dict):
            print("Invalid DMarket Immortal response format.")
            return ImmortalScan(list(offers_by_id.values()) if pages_fetched else None, False, pages_fetched)

        pages_fetched += 1
        page_offers = data.get("offers") or data.get("objects") or data.get("items") or []
        if not isinstance(page_offers, list) or not page_offers:
            complete = True
            break
        page_prices: list[float] = []
        for offer in page_offers:
            if isinstance(offer, dict):
                price = watcher.extract_price_usd(offer)
                if price is not None and price > 0:
                    page_prices.append(price)
                if price is not None and price > MAX_PRICE:
                    continue
                offer_id = watcher.extract_id(offer)
                if offer_id:
                    offers_by_id[offer_id] = offer

        next_token = str(data.get("pageToken") or "").strip()
        page_min = min(page_prices) if page_prices else None
        page_max = max(page_prices) if page_prices else None
        sorted_page = page_prices == sorted(page_prices)
        if (
            sorted_page
            and page_min is not None
            and page_min > MAX_PRICE
            and (previous_page_max is None or page_min >= previous_page_max)
        ):
            complete = True
            break
        if (
            sorted_page
            and page_max is not None
            and page_max >= MAX_PRICE
            and (previous_page_max is None or page_min is None or page_min >= previous_page_max)
        ):
            complete = True
            break
        if not next_token or next_token == page_token or next_token in seen_tokens:
            complete = True
            break
        seen_tokens.add(next_token)
        previous_page_max = page_max
        page_token = next_token
        time.sleep(PAGE_DELAY_SEC)

    return ImmortalScan(list(offers_by_id.values()), complete, pages_fetched)


def build_immortal_reports() -> list[str]:
    scan = fetch_immortal_offers()
    offers = scan.offers
    if offers is None:
        return ["❌ دریافت فهرست Immortal از DMarket ناموفق بود."]

    groups = group_immortal_offers(offers)
    if not groups:
        status = "اسکن کامل بود." if scan.complete else "اسکن به سقف صفحه رسید و کامل نیست."
        return [f"📭 آیتم Immortal زیر سقف ${MAX_PRICE:.2f} پیدا نشد. {status}"]

    displayed_offers = sum(len(prices) for _title, prices in groups)
    completeness = "کامل" if scan.complete else "⚠️ ناقص (محدودیت صفحه/خطای API)"
    header = (
        f"✨ <b>آیتم‌های Immortal (تا ${MAX_PRICE:.2f})</b>\n"
        f"مدل‌ها: {len(groups)} | آفرهای نمایش‌داده‌شده: {displayed_offers}\n"
        f"صفحات: {scan.pages_fetched} | وضعیت: {completeness}"
    )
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
    if len(reports) > 1:
        reports[0] = f"{reports[0]}\n📄 بخش 1 از {len(reports)}"
        for index in range(1, len(reports)):
            reports[index] = reports[index].replace(
                "✨ <b>ادامه Immortal</b>",
                f"✨ <b>ادامه Immortal — بخش {index + 1} از {len(reports)}</b>",
                1,
            )
    return reports
