# dmarket-fractal-watcher

DMarket API requests use the shared `dmarket_signing.py` signer. A single
Telegram dispatcher polls and routes commands using `tg_offset.txt` and
`last_update_id.txt`; report scripts delegate to it rather than polling the
shared bot update queue independently. The Arcana report only includes offers
whose title matches the requested item, separates trade-locked and tradable
offers, and removes statistically anomalous low prices when there are at least
four offers in a group. GitHub Actions serializes runs so offsets and tracked
state are not committed by overlapping jobs.

The Telegram `/immortal` command lists Dota 2 Immortal offers up to the
configured `MAX_PRICE` (default `$300`), showing at most the three cheapest
offers for each title. It follows DMarket pagination to the price cap and
marks results incomplete if the page limit or API prevents a complete scan.

The Arcana report searches beyond the first page of fuzzy title matches. Profit
models buying at the cheapest listing and selling to the highest target:
`target * 0.95 - listing`, with ROI measured against the listing price and
currency rounded to cents.

`/sold` uses DMarket's authenticated closed-offers endpoint with
`Status=successful` and a seven-day close-time window. This endpoint reports
sales on the API-key owner's account, not all marketplace sellers. Missing
API credentials or failed queries are reported as unavailable; disappeared
offers and older unverified records are never presented as confirmed sales.

Bot messages and scan summaries are printed and saved in `logs/` and
`latest_output.txt`. These local test outputs are ignored by Git.