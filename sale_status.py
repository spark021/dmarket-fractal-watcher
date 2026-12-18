def is_confirmed_sale(info: dict) -> bool:
    return (
        str(info.get("sale_status") or "").strip().casefold() == "sold"
        and info.get("sale_confirmed") is True
        and bool(str(info.get("sale_source") or "").strip())
    )
