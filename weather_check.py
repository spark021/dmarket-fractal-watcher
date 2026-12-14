def fetch_all_highest_targets(titles: list[str]) -> dict[str, float | None]:
    result: dict[str, float | None] = {t: None for t in titles}

    for title in titles:
        decoded_path = f"/marketplace-api/v1/targets-by-title/{GAME_ID}/{title}"
        encoded_path = f"/marketplace-api/v1/targets-by-title/{GAME_ID}/{requests.utils.quote(title, safe='')}"
        headers = sign_dmarket_request("GET", decoded_path)
        try:
            resp = HTTP.get(f"{DMARKET_API_URL}{encoded_path}", headers=headers, timeout=20)
            if resp.ok:
                data = resp.json() or {}
                orders = data.get("orders") or []
                prices: list[float] = []
                for o in orders:
                    if not isinstance(o, dict):
                        continue
                    raw_p = o.get("price")
                    if raw_p is None:
                        continue
                    try:
                        val = float(raw_p)
                        if val > 0:
                            # در targets-by-title قیمت به سنت است (مثلاً "100" یعنی $1.00 یا "155000" یعنی $1550.00)
                            prices.append(round(val / 100.0, 2))
                    except (ValueError, TypeError):
                        continue
                if prices:
                    result[title] = max(prices)
        except Exception as err:
            print(f"خطا در targets-by-title برای {title}: {err}")
        time.sleep(0.15)

    # اگر برای آیتمی در targets-by-title چیزی نیامد، از aggregated-prices کمک می‌گیریم
    missing = [t for t, v in result.items() if v is None]
    if missing:
        agg_path = "/marketplace-api/v1/aggregated-prices"
        payload_obj = {
            "filter": {
                "game": GAME_ID,
                "titles": missing,
            },
            "limit": "100",
        }
        body_str = json.dumps(payload_obj, separators=(",", ":"))
        headers = sign_dmarket_request("POST", agg_path, body=body_str, is_json=True)
        try:
            resp = HTTP.post(f"{DMARKET_API_URL}{agg_path}", data=body_str, headers=headers, timeout=20)
            if resp.ok:
                data = resp.json() or {}
                for row in data.get("aggregatedPrices") or []:
                    if not isinstance(row, dict):
                        continue
                    t_name = str(row.get("title") or "").strip()
                    raw_order = row.get("orderBestPrice")
                    if t_name in result and result[t_name] is None and raw_order is not None:
                        try:
                            val = float(raw_order.get("Amount") if isinstance(raw_order, dict) else raw_order)
                            if val > 0:
                                result[t_name] = round(val / 100.0, 2)
                        except (ValueError, TypeError):
                            pass
        except Exception as err:
            print(f"خطا در aggregated-prices: {err}")

    return result
