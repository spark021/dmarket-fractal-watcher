import time

import arcana_check
import gem_list
import immortal_check
import weather_check
import watcher
from output_logger import record_output
from sale_status import is_confirmed_sale


BOT_TOKEN = gem_list.BOT_TOKEN
MAX_WEATHER_CMD_AGE_SEC = 1800
MAX_ARCANA_CMD_AGE_SEC = 7200


def _command_age_limit(text: str) -> int:
    lowered = text.strip().lower()
    if lowered in ("/weather", "weather"):
        return MAX_WEATHER_CMD_AGE_SEC
    if lowered in ("/arcana", "arcana"):
        return MAX_ARCANA_CMD_AGE_SEC
    return gem_list.MAX_CMD_AGE_SEC


def main() -> None:
    if not BOT_TOKEN:
        record_output("telegram-dispatcher", "ربات اجرا نشد: BOT_TOKEN تنظیم نشده است.")
        return

    offset = gem_list.read_int(gem_list.TG_OFFSET_FILE)
    last_done = gem_list.read_int(gem_list.LAST_UPD_FILE)
    params: dict = {"timeout": 1, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset

    resp = gem_list.http_get_retry(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params=params,
        timeout=15,
        retries=3,
    )
    if resp is None:
        record_output("telegram-dispatcher", "دریافت آپدیت‌های تلگرام ناموفق بود.")
        return

    resp.raise_for_status()
    updates = resp.json().get("result") or []
    now_ts = int(time.time())
    max_id = last_done or 0
    pending: list[tuple[dict, str, str]] = []
    seen_update_ids: set[int] = set()

    for update in updates:
        if not isinstance(update, dict):
            continue
        update_id = update.get("update_id")
        if isinstance(update_id, int):
            if update_id in seen_update_ids:
                continue
            seen_update_ids.add(update_id)
            max_id = max(max_id, update_id)
            if last_done is not None and update_id <= last_done:
                continue

        message = update.get("message")
        if not isinstance(message, dict):
            continue
        text = str(message.get("text") or "").strip()
        chat_id = str(((message.get("chat") or {}).get("id")) or "").strip()
        if not text or not chat_id:
            continue

        message_date = message.get("date")
        if (
            isinstance(message_date, int)
            and now_ts - message_date > _command_age_limit(text)
        ):
            continue
        pending.append((update, text, chat_id))

    if not pending:
        if max_id > 0:
            gem_list.write_int(gem_list.TG_OFFSET_FILE, max_id + 1)
            gem_list.write_int(gem_list.LAST_UPD_FILE, max_id)
        record_output("telegram-dispatcher", "آپدیت تازه‌ای برای پردازش وجود نداشت.")
        return

    state: dict[str, dict] | None = None
    blocked: dict[str, dict] | None = None
    sold: dict[str, dict] | None = None
    weather_chats: list[str] = []
    arcana_chats: list[str] = []
    immortal_chats: list[str] = []

    for _update, raw_text, chat_id in pending:
        command = raw_text.lower()
        if command in ("/list", "/start", "لیست"):
            if state is None:
                state = gem_list.load_json_dict(gem_list.STATE_FILE)
                blocked = gem_list.load_json_dict(gem_list.BLOCKED_FILE)
            gem_list.send_list_to_chat(
                chat_id,
                gem_list.build_grouped_gem_list(state, blocked or {}),
            )
        elif command in ("/sold", "فروش رفته", "فروش‌رفته"):
            if sold is None:
                sold = gem_list.load_json_dict(gem_list.SOLD_FILE)
            confirmed_sales = watcher.fetch_user_closed_sales(sold)
            if confirmed_sales is None:
                if any(is_confirmed_sale(info) for info in sold.values()):
                    gem_list.send_sold_to_chat(chat_id, sold)
                else:
                    gem_list.send_message(
                        chat_id,
                        "⚠️ فروش تأییدشده قابل بررسی نیست؛ کلیدهای API حساب DMarket "
                        "را تنظیم کنید. ناپدیدشدن آفر به‌تنهایی فروش محسوب نمی‌شود.",
                        "/sold",
                    )
            else:
                gem_list.send_sold_to_chat(chat_id, confirmed_sales)
        elif command.startswith("/block"):
            if state is None:
                state = gem_list.load_json_dict(gem_list.STATE_FILE)
            if blocked is None:
                blocked = gem_list.load_json_dict(gem_list.BLOCKED_FILE)
            gem_list.send_message(
                chat_id,
                gem_list.handle_block_command(raw_text, state, blocked),
                "/block",
            )
        elif command.startswith("/unblock"):
            if blocked is None:
                blocked = gem_list.load_json_dict(gem_list.BLOCKED_FILE)
            gem_list.send_message(
                chat_id,
                gem_list.handle_unblock_command(raw_text, blocked),
                "/unblock",
            )
        elif command in ("/weather", "weather") and chat_id not in weather_chats:
            weather_chats.append(chat_id)
        elif command in ("/arcana", "arcana") and chat_id not in arcana_chats:
            arcana_chats.append(chat_id)
        elif command in ("/immortal", "immortal") and chat_id not in immortal_chats:
            immortal_chats.append(chat_id)

    if weather_chats:
        report = weather_check.build_weather_report()
        for chat_id in weather_chats:
            weather_check.send_message(chat_id, report, "/weather")

    if arcana_chats:
        report = arcana_check.build_arcana_report()
        for chat_id in arcana_chats:
            arcana_check.send_message(chat_id, report, "/arcana")

    if immortal_chats:
        reports = immortal_check.build_immortal_reports()
        for chat_id in immortal_chats:
            for report in reports:
                gem_list.send_message(chat_id, report, "/immortal")

    if max_id > 0:
        gem_list.write_int(gem_list.TG_OFFSET_FILE, max_id + 1)
        gem_list.write_int(gem_list.LAST_UPD_FILE, max_id)


if __name__ == "__main__":
    main()
