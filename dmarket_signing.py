import hashlib
import hmac
import os
import time

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
except ImportError:
    Ed25519PrivateKey = None
    serialization = None


def _sign_ed25519(private_key_str: str, message: bytes) -> str | None:
    if Ed25519PrivateKey is None or serialization is None or not private_key_str:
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
            return Ed25519PrivateKey.from_private_bytes(raw).sign(message).hex()
    except (TypeError, ValueError):
        return None
    return None


def sign_dmarket_request(
    method: str,
    decoded_path_and_query: str,
    body: str = "",
    is_json: bool = False,
) -> dict[str, str]:
    public_key = os.getenv("DMARKET_PUBLIC_KEY", "").strip()
    private_key = os.getenv("DMARKET_PRIVATE_KEY", "").strip()
    timestamp = str(int(time.time()))
    string_to_sign = f"{method.upper()}{decoded_path_and_query}{body}{timestamp}"
    headers = {"Accept": "application/json"}
    if is_json:
        headers["Content-Type"] = "application/json"

    if public_key and private_key:
        message = string_to_sign.encode("utf-8")
        ed_signature = _sign_ed25519(private_key, message)
        if ed_signature:
            headers.update({
                "X-Api-Key": public_key,
                "X-Sign-Date": timestamp,
                "X-Request-Sign": f"dmar ed25519 {ed_signature}",
            })
            return headers

        try:
            key_bytes = bytes.fromhex(private_key)
        except ValueError:
            key_bytes = private_key.encode("utf-8")
        signature = hmac.new(key_bytes, message, hashlib.sha256).hexdigest()
        headers.update({
            "X-Api-Key": public_key,
            "X-Sign-Date": timestamp,
            "X-Request-Sign": f"dmar {signature}",
        })
    elif public_key:
        headers["X-Api-Key"] = public_key

    return headers
