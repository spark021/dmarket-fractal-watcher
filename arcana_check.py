import hashlib
import hmac
import html
import json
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

ARCANA_OFFSET_FILE = Path("arcana_tg_offset.txt")
ARCANA_LAST_UPD_FILE = Path("arcana_last_update_id.txt")
MAX_CMD_AGE_SEC = 7200  # ۲ ساعت برای پوشش تاخیر اجرای خودکار
FEE_RATE = 0.05  # ۵ درصد کارمزد فروش در DMarket
MIN_VALID_ARCANA_PRICE = 5.0  # حداقل قیمت منطقی برای جلوگیری از آفرهای پرت یا نامعتبر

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


def sign_dmarket_request(
    method: str,
    decoded_path_and_query: str,
    body: str = "",
    is_json: bool = False,
) -> dict[str, str]:
    timestamp = str(int(time.time()))
    string_to_sign = f"{method.upper()}{decoded_path_and_query}{body}{timestamp}"
    headers: dict[str, str] = {"Accept": "application/json"}
    if is_json:
        headers["Content-Type"] = "application/json"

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
                if price is None or price < MIN_VALID_ARCANA_PRICE:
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
                if price is None or price < MIN_VALID_ARCANA_PRICE:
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
                t_name = str(row.get("title") or "").strip()
                best_order = cents_to_usd(row.get("orderBestPrice"))
                if t_name in result and best_order is not None and best_order >= MIN_VALID_ARCANA_PRICE:
                    result[t_name] = best_order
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
        "⚔️ <b>بررسی Arcanaها (از گران‌ترین به ارزان‌ترین | کارمزد ۵٪)</b>",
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
        timeout=20,
    )
    if r is not None:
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

    offset = read_int(ARCANA_OFFSET_FILE)
    last_done = read_int(ARCANA_LAST_UPD_FILE)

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
        print("دریافت آپدیت‌های تلگرام در arcana_check ناموفق بود؛ رد شدن از این چرخه.")
        return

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
        if txt in ("/arcana", "arcana") and chat_id:
            should_run = True
            if chat_id not in target_chats:
                target_chats.append(chat_id)

    if max_id > 0:
        write_int(ARCANA_OFFSET_FILE, max_id + 1)
        write_int(ARCANA_LAST_UPD_FILE, max_id)

    if should_run and target_chats:
        report = build_arcana_report()
        for cid in target_chats:
            send_message(cid, report)


if __name__ == "__main__":
    main()
