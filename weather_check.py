import hashlib
import hmac
import html
import os
from pathlib import Path
import time
import requests

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    HAS_CRYPTO = True
except Exception:
    HAS_CRYPTO = False

BOT_TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("NEW_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)
DMARKET_PUBLIC_KEY = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
DMARKET_PRIVATE_KEY = os.getenv("DMARKET_PRIVATE_KEY", "").strip()
DMARKET_API_URL = os.getenv("DMARKET_API_URL", "https://api.dmarket.com").strip().rstrip("/")
GAME_ID = os.getenv("GAME_ID", "9a92").strip()

WEATHER_OFFSET_FILE = Path("weather_tg_offset.txt")
WEATHER_LAST_UPD_FILE = Path("weather_last_update_id.txt")
MAX_CMD_AGE_SEC = 900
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


def _sign_ed25519(private_key_str: str, message: bytes) -> str | None:
    if not HAS_CRYPTO or not private_key_str:
        return None
    try:
        if "BEGIN" in private_key_str:
            key = serialization.load_pem_private_key(private_key_str.encode("utf-8"), password=None)
            if isinstance(key, Ed25519PrivateKey):
                return key.sign(message).hex()
        raw = bytes.fromhex(private_key_str)
        if len(raw) == 64:
            raw = raw[:32]
        if len(raw) == 32:
            key = Ed25519PrivateKey.from_private_bytes(raw)
            return key.sign(message).hex()
    except Exception:
        return None
    return None


def sign_dmarket_request(method: str, path_and_query: str, body: str = "") -> dict[str, str]:
    timestamp = str(int(time.time()))
    string_to_sign = f"{method.upper()}{path_and_query}{body}{timestamp}"
    headers: dict[str, str] = {"Accept": "application/json"}

    if DMARKET_PUBLIC_KEY and DMARKET_PRIVATE_KEY:
        ed_sig = _sign_ed25519(DMARKET_PRIVATE_KEY, string_to_sign.encode("utf-8"))
        if ed_sig:
            headers.update({
                "X-Api-Key": DMARKET_PUBLIC_KEY,
                "X-Sign-Date": timestamp,
                "X-Request-Sign": f"dmar ed25519 {ed_sig}",
            })
            return headers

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


def parse_usd_price(raw_val: object) -> float | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, dict):
        raw_val = (
            raw_val.get("USD")
            or raw_val.get("amount")
            or raw_val.get("usd")
            or raw_val.get("value")
            or raw_val.get("price")
        )
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
        if val <= 0:
            return None
        if val > 10000:
            val = val / 100.0
        return round(val, 2)
    except (ValueError, TypeError):
        return None


def offer_has_trade_lock(offer: dict) -> bool:
    for section_key in ("extra", "dota2", "attributes"):
        sec = offer.get(section_key)
        if isinstance(sec, dict):
            for k in ("tradeLockDuration", "tradeLock", "tradable", "isTradable"):
                if k in sec and sec[k] is not None:
                    v = sec[k]
                    if isinstance(v, (int, float)) and v > 0:
                        return True
                    if isinstance(v, str) and v.strip() not in ("", "0", "false", "False", "none", "None"):
                        return True
                    if isinstance(v, bool) and k in ("tradable", "isTradable"):
                        return not v

    for k in ("tradeLockDuration", "tradeLock", "tradable", "isTradable"):
        if k in offer and offer[k] is not None:
            v = offer[k]
            if isinstance(v, (int, float)) and v > 0:
                return True
            if isinstance(v, str) and v.strip() not in ("", "0", "false", "False", "none", "None"):
                return True
            if isinstance(v, bool) and k in ("tradable", "isTradable"):
                return not v

    return False


def fetch_lowest_sell_prices(title: str) -> tuple[float | None, float | None]:
    encoded_title = requests.utils.quote(title)
    path_and_query = (
        f"/exchange/v1/market/items/v2"
        f"?title={encoded_title}"
        f"&orderBy=price&orderDir=asc"
        f"&isLoggedIn=false"
        f"&gameId={GAME_ID}"
        f"&pageSize=100"
        f"&side=market&currency=USD&platform=browser"
    )
    url = f"{DMARKET_API_URL}{path_and_query}"
    headers = sign_dmarket_request("GET", path_and_query)

    min_locked: float | None = None
    min_unlocked: float | None = None

    try:
        resp = HTTP.get(url, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json() or {}
        offers = data.get("offers") or data.get("objects") or data.get("items") or []
        if isinstance(offers, list):
            for obj in offers:
                if not isinstance(obj, dict):
                    continue
                price = None
                if obj.get("priceCents") is not None:
                    try:
                        p = round(float(obj["priceCents"]) / 100.0, 2)
                        if p > 0:
                            price = p
                    except (ValueError, TypeError):
                        price = None
                if price is None:
                    price = parse_usd_price(obj.get("price"))
                if price is None:
                    continue

                if offer_has_trade_lock(obj):
                    if min_locked is None or price < min_locked:
                        min_locked = price
                else:
                    if min_unlocked is None or price < min_unlocked:
                        min_unlocked = price
    except Exception as err:
        print(f"خطا در دریافت قیمت فروش برای {title}: {err}")

    return min_locked, min_unlocked


def extract_target_price_from_row(row: dict) -> float | None:
    for key in ("price", "targetPrice", "amount", "bestPrice", "maxPrice", "priceCents"):
        if key not in row or row[key] is None:
            continue
        raw = row[key]
        if key == "priceCents":
            try:
                raw = float(raw) / 100.0
            except (ValueError, TypeError):
                continue
        p = parse_usd_price(raw)
        if p is not None:
            return p
    return None


def collect_target_prices_recursive(obj: object, prices: list[float], depth: int = 0) -> None:
    if depth > 5 or obj is None:
        return
    if isinstance(obj, list):
        for item in obj:
            collect_target_prices_recursive(item, prices, depth + 1)
    elif isinstance(obj, dict):
        row_price = extract_target_price_from_row(obj)
        if row_price is not None:
            prices.append(row_price)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                collect_target_prices_recursive(v, prices, depth + 1)


def fetch_highest_target_price(title: str) -> float | None:
    encoded_path_title = requests.utils.quote(title, safe="")
    encoded_query_title = requests.utils.quote(title)
    candidates = [
        f"/marketplace-api/v1/targets-by-title/{GAME_ID}/{encoded_path_title}",
        f"/marketplace-api/v1/targets-by-title/{GAME_ID}/{encoded_path_title}?limit=50",
        f"/exchange/v1/target/best-offers?Title={encoded_query_title}&GameId={GAME_ID}",
    ]

    for path_and_query in candidates:
        url = f"{DMARKET_API_URL}{path_and_query}"
        headers = sign_dmarket_request("GET", path_and_query)
        try:
            resp = HTTP.get(url, headers=headers, timeout=20)
            if resp.status_code in (400, 401, 403, 404):
                continue
            resp.raise_for_status()
            data = resp.json() or {}

            found_prices: list[float] = []
            items = (
                data.get("targets")
                or data.get("orders")
                or data.get("offers")
                or data.get("objects")
                or data.get("items")
            )
            if isinstance(items, list):
                for row in items:
                    if isinstance(row, dict):
                        p = extract_target_price_from_row(row)
                        if p is not None:
                            found_prices.append(p)
            else:
                collect_target_prices_recursive(data, found_prices)

            if found_prices:
                return round(max(found_prices), 2)
        except Exception:
            continue

    return None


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
    rows: list[dict] = []

    for title in WEATHER_ITEMS:
        short_name = title.replace("Genuine Weather ", "")
        min_locked, min_unlocked = fetch_lowest_sell_prices(title)
        max_target = fetch_highest_target_price(title)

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
        time.sleep(0.2)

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


def send_message(chat_id: str, text: str) -> None:
    if not BOT_TOKEN:
        return
    r = HTTP.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=20,
    )
    r.raise_for_status()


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


def main() -> None:
    if not BOT_TOKEN:
        return

    offset = read_int(WEATHER_OFFSET_FILE)
    last_done = read_int(WEATHER_LAST_UPD_FILE)

    params: dict = {"timeout": 1, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset

    resp = HTTP.get(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params=params,
        timeout=15,
    )
    resp.raise_for_status()
    updates = resp.json().get("result") or []
    if not updates:
        return

    now_ts = int(time.time())
    max_id = last_done or 0
    should_run = False
    target_chats: list[str] = []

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

        if isinstance(uid, int) and last_done is not None and uid <= last_done:
            continue

        txt = str(msg.get("text") or "").strip().lower()
        chat_id = str(((msg.get("chat") or {}).get("id")) or "").strip()
        if txt in ("/weather", "weather") and chat_id:
            should_run = True
            if chat_id not in target_chats:
                target_chats.append(chat_id)

    if max_id > 0:
        write_int(WEATHER_OFFSET_FILE, max_id + 1)
        write_int(WEATHER_LAST_UPD_FILE, max_id)

    if should_run and target_chats:
        report = build_weather_report()
        for cid in target_chats:
            send_message(cid, report)


if __name__ == "__main__":
    main()
