from datetime import datetime, timezone
import math


def is_confirmed_sale(info: dict) -> bool:
    return (
        str(info.get("sale_status") or "").strip().casefold() == "sold"
        and info.get("sale_confirmed") is True
        and bool(str(info.get("sale_source") or "").strip())
    )


def sale_timestamp(info: dict) -> int | None:
    timestamp = info.get("sold_ts")
    if isinstance(timestamp, (int, float)):
        try:
            return int(timestamp) if math.isfinite(timestamp) else None
        except (OverflowError, ValueError):
            return None

    raw_date = str(info.get("sold_at") or "").strip()
    if not raw_date:
        return None
    try:
        parsed = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except ValueError:
        return None
