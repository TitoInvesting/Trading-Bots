# Read-only feeds and fractional paper trading

This batch adds **market data only**, not Alpaca or OANDA execution. All simulated
orders still require the local circuit breaker and paper broker. No packages,
schema changes, broker account access, or live order routes were added.

From this directory, the explicit commands are:

```sh
python3 service.py init-crypto
python3 service.py init-forex EUR_USD,GBP_USD
python3 service.py fetch-crypto 1Hour 100
python3 service.py fetch-forex EUR_USD,USD_JPY H1 100
```

Initialization creates a $1,000 **simulated** account only if the named paper
account is absent. It does not reset balances or overwrite existing limits.
The fetch commands open no ledger connection and place zero orders.

The named credentials are read at runtime from Secrets:
`ALPACA_CRYPTO_API_KEY`, `ALPACA_CRYPTO_SECRET_KEY`,
`OANDA_FOREX_PAPER_API_KEY`. Never paste their values into commands or code.
Testing uses fake credentials and mocked HTTP; provider access/entitlements
have not been verified by these offline tests.

Preview still defaults to SQLite. An explicitly selected PostgreSQL backend
uses that environment's database; workspace PostgreSQL is development, not a
back door to production. These commands do not publish or synchronize databases.

## Safety and limitations

- Alpaca crypto bars come only from `data.alpaca.markets`, one GET per symbol.
  BTC, ETH, DOGE and SOL against USD are the only allowed coins. Still-forming
  bars are omitted according to their timeframe.
- Forex candles come only from `api-fxpractice.oanda.com`, with mid prices and
  `complete is True`. No `api-fxtrade` or external order endpoint is used.
- Never send orders to Alpaca or OANDA, including their paper/practice execution
  endpoints. Those credentials authorize market-data reads only in this app.
- Automatic HTTP redirects are refused to avoid forwarding credential headers.
- Both adapters normalize UTC OHLC data and reject unhealthy bars. The polling
  adapter retains previous data on failed/corrupt refreshes and advances only
  for newer bars; it does not run automatically.
- New entries respect the existing liquidity rules: crypto entries are blocked
  8pm–4am ET and on weekends; forex entries observe weekend and 5pm–6pm ET
  rollover blackouts. These entry guards do not trap existing positions.
- Fractional quantities round **down** to the configured step, bounded by
  risk and available cash/margin including costs. All six futures specs and
  their original integer sizing paths remain unchanged.
- Crypto spot margin is the current price in cents per unit. Forex margin,
  basis-point costs, tick specifications and USD conversion factors are
  **paper placeholders**, not verified broker quotations. In particular,
  USD/JPY's `point_value=0.007` is only an approximation.
- Gemini allows at least 512 output tokens, joins final text rather than
  thinking parts, and reports scrubbed HTTP errors. Existing spend limits
  account for the larger request budget and reported thinking-token usage.
  Model names and account access still require provider verification.
- Model size reductions retain fractional steps and can never enlarge an order.

The normal runner remains unchanged and requires explicit `BARS_CSV` setup.
These additions do **not** start a live polling runner or enable broker trading.
