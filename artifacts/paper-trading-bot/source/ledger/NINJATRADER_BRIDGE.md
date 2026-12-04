# NinjaTrader 8 → local paper simulation

**Paper / `prop_sim` ONLY. Live accounts are always refused.** This is an
inbound OHLC-bar endpoint, not a NinjaTrader order connector. It never sends
orders, account instructions, or credentials to NinjaTrader or another venue.
Every simulated fill still uses the circuit breaker and local paper broker.

## Historical files

In NinjaTrader 8, open the Historical Data window from the Control Center's
Tools menu. Use Export for the chosen instrument, date range and bar period.
Export OHLC **bars**, not raw tick/market-depth replay data. Save the `.txt`
or `.csv`, or a ZIP containing that export as its first non-directory member.
Semicolons and commas are supported:

```text
20261201 150000;20000;20002;19999;20001;100
20261201 150100 1234567;20001;20003;20000;20002;150
```

From `artifacts/paper-trading-bot/source/ledger/`:

```sh
python3 service.py cost-stress /path/to/export.txt MNQ
python3 service.py cost-stress /path/to/export.zip MNQ pullback
python3 service.py eval-sim /path/to/export.csv MNQ
python3 service.py holdout /path/to/export.txt MNQ owner-strategy-name
```

These commands auto-detect NinjaTrader versus FirstRate. NinjaTrader times
default to **UTC**; FirstRate keeps its existing US Eastern assumption.
For another export timezone, use
`market_data.load_ninjatrader(path, "MNQ", tz="America/New_York")`.
Subseconds are discarded, headers/bad rows counted, and bars sorted oldest-first.
Multiple subsecond bars can therefore share a timestamp; use time-based bars
with distinct whole-second timestamps before backtesting. Holdout names retain
the existing one-look-only restriction.

## Optional authenticated inbound bars

Set a strong, dedicated **`NT_BRIDGE_TOKEN` in Replit Secrets**, then restart
the app. Never put its value in source, URLs, screenshots or logs. With no token
configured, the endpoint returns `503`. Keep HTTPS and send the token only in
the `Authorization: Bearer <token>` header.

Send `POST /api/ninjatrader/bar` with `Content-Type: application/json`:

```json
{"account_id":1,"instrument":"MNQ","ts":"2026-12-01T15:00:00Z",
 "o":20000,"h":20002,"l":19999,"c":20001,"bot":"pullback"}
```

Replace `account_id` with your **paper/prop_sim** ID. If omitted, the first
eligible futures account is chosen. `bot` is `pullback` (default) or `trend`.
An external sender must submit **closed bars in order**, waiting for each
response. This batch does not install NinjaScript or an automatic NT8 sender.
Check dashboard pause controls before sending: the bridge never resumes you.

The bridge stores history for warm-up (22+ bars for default strategies), checks
stops and watchdogs even while paused. Existing breaker policy is unchanged:
watchdog pauses permit reducing exits, but **manual pauses can refuse stops
and flatten orders**. Inspect `refused` results and urgent flatten alerts.
UTC offsets of zero normalize to UTC seconds. Duplicate timestamps for
the same account/instrument return `duplicate: true` without another cycle.
Accepted bars are committed before simulation; a failed later cycle is not
automatically replayed on retry. Review decisions/alerts before continuing.
For multi-instrument accounts, send every held instrument regularly: marks and
flattening use last-known bridge quotes; missing flatten prices raise urgent
alerts rather than invent fills.

Responses: `200` summary, `400` malformed/unhealthy input, `401` bad bearer
token, `403` live/ineligible account, `404` no eligible account, `503` disabled.
No dashboard login cookie or form CSRF token is needed for this bearer-only API.
`create_app(..., sync_fn=callback)` optionally notifies a no-argument callback
after successful requests (including duplicates); native SQL commits remain
the persistence mechanism. This callback does not enable orders or snapshot sync.
