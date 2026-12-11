import base64
import json
import os
import time
import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

DMARKET_PUBLIC_KEY = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
DMARKET_PRIVATE_KEY = os.getenv("DMARKET_PRIVATE_KEY", "").strip()

API_HOST = "https://api.dmarket.com"
OFFERS_PATH = "/marketplace-api/v2/offers"


def _load_ed25519_key(private_key_str: str) -> Ed25519PrivateKey:
    raw = private_key_str.strip()
    if "BEGIN" in raw and "PRIVATE KEY" in raw:
        key_obj = load_pem_private_key(raw.encode("utf-8"), password=None)
        if not isinstance(key_obj, Ed25519PrivateKey):
            raise ValueError("کلید خصوصی PEM از نوع Ed25519 نیست.")
        return key_obj

    try:
        key_bytes = bytes.fromhex(raw)
    except ValueError:
        key_bytes = base64.b64decode(raw)

    if len(key_bytes) == 64:
        key_bytes = key_bytes[:32]
    return Ed25519PrivateKey.from_private_bytes(key_bytes)


def build_signed_headers(method: str, path_with_query: str, body: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "User-Agent": "dmarket-fractal-watcher/1.0",
    }
    if DMARKET_PUBLIC_KEY and DMARKET_PRIVATE_KEY:
        timestamp = str(int(time.time()))
        signing_string = f"{method.upper()}{path_with_query}{body}{timestamp}"
        private_key = _load_ed25519_key(DMARKET_PRIVATE_KEY)
        signature_hex = private_key.sign(signing_string.encode("utf-8")).hex()
        headers["X-Api-Key"] = DMARKET_PUBLIC_KEY
        headers["X-Sign-Date"] = timestamp
        headers["X-Request-Sign"] = f"dmar ed25519 {signature_hex}"
    return headers


def main() -> None:
    if not DMARKET_PUBLIC_KEY or not DMARKET_PRIVATE_KEY:
        print("کلیدهای API خالی هستند!")
        return

    params = {"game_id": "dota2", "limit": "50"}
    req = requests.Request("GET", f"{API_HOST}{OFFERS_PATH}", params=params)
    prepared = req.prepare()
    path_with_query = prepared.url.replace(API_HOST, "", 1)
    headers = build_signed_headers("GET", path_with_query, body="")
    prepared.headers.update(headers)

    resp = requests.Session().send(prepared, timeout=20)
    print(f"status={resp.status_code}")
    data = resp.json()
    items = data.get("items", []) if isinstance(data, dict) else []
    print(f"total={data.get('total')} | fetched={len(items)}")

    fractals = [
        it for it in items
        if "fractal horns of inner abysm" in str(it).lower()
    ]
    print(f"fractals_in_first_50={len(fractals)}")

    sample = fractals[0] if fractals else (items[0] if items else None)
    if sample:
        print("sample_keys:", list(sample.keys()))
        print("sample_json:", json.dumps(sample, ensure_ascii=False)[:1200])


if __name__ == "__main__":
    main()
