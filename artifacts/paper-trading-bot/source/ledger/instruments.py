"""Instrument specs for the paper broker (2026-11-16).

PLACEHOLDERS: tick sizes and point values are standard CME micro contract specs as far as known;
margin_cents and fee_cents are NOT from any firm. Replace margin and fees with the chosen firm's numbers
(copy from its help center) before trusting any paper result. Verify the specs against CME before live use.
"""
SPECS = {
    # symbol: tick size (points), dollars per point, placeholder margin per contract (cents), placeholder fee per contract per side (cents)
    "MNQ": dict(tick=0.25, point_value=2.0, margin_cents=50_000, fee_cents=50),
    "MES": dict(tick=0.25, point_value=5.0, margin_cents=50_000, fee_cents=50),
    "MYM": dict(tick=1.0, point_value=0.5, margin_cents=50_000, fee_cents=50),
    "M2K": dict(tick=0.1, point_value=5.0, margin_cents=50_000, fee_cents=50),
    "MGC": dict(tick=0.1, point_value=10.0, margin_cents=50_000, fee_cents=50),
    "MCL": dict(tick=0.01, point_value=100.0, margin_cents=50_000, fee_cents=50),
    # PLACEHOLDER paper-only spot specs; not a provider fee/margin quotation.
    "BTC/USD": dict(tick=0.01, step=0.0001, fractional=True, spot_margin=True,
                    point_value=1.0, margin_cents=0, fee_cents=0, fee_bps=25),
    "ETH/USD": dict(tick=0.01, step=0.001, fractional=True, spot_margin=True,
                    point_value=1.0, margin_cents=0, fee_cents=0, fee_bps=25),
    "SOL/USD": dict(tick=0.01, step=0.01, fractional=True, spot_margin=True,
                    point_value=1.0, margin_cents=0, fee_cents=0, fee_bps=25),
    "DOGE/USD": dict(tick=0.0001, step=1.0, fractional=True, spot_margin=True,
                     point_value=1.0, margin_cents=0, fee_cents=0, fee_bps=25),
    # PLACEHOLDERS: margin per unit, bps cost, and quote-to-USD conversion.
    "EUR_USD": dict(tick=0.0001, step=100.0, fractional=True, point_value=1.0,
                    margin_cents=200, fee_cents=0, fee_bps=2),
    "GBP_USD": dict(tick=0.0001, step=100.0, fractional=True, point_value=1.0,
                    margin_cents=200, fee_cents=0, fee_bps=2),
    "AUD_USD": dict(tick=0.0001, step=100.0, fractional=True, point_value=1.0,
                    margin_cents=200, fee_cents=0, fee_bps=2),
    "USD_CAD": dict(tick=0.0001, step=100.0, fractional=True, point_value=1.0,
                    margin_cents=200, fee_cents=0, fee_bps=2),
    "USD_CHF": dict(tick=0.0001, step=100.0, fractional=True, point_value=1.0,
                    margin_cents=200, fee_cents=0, fee_bps=2),
    # Approximate USD/unit per JPY price point, NOT a live FX conversion rate.
    "USD_JPY": dict(tick=0.01, step=100.0, fractional=True, point_value=0.007,
                    margin_cents=200, fee_cents=0, fee_bps=2),
}


def spec(instrument):
    if instrument not in SPECS:
        raise KeyError(f"no spec for {instrument}: add it to instruments.SPECS")
    return SPECS[instrument]
