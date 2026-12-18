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
offers for each title. `/sold` only displays entries explicitly marked as
confirmed sales (`sale_status: "sold"`, `sale_confirmed: true`, and a non-empty
`sale_source`). The watcher does not infer a sale from an offer disappearing
from the active market; without a marketplace-wide confirmed-sale signal,
disappeared offers remain unclassified.