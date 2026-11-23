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
}


def spec(instrument):
    if instrument not in SPECS:
        raise KeyError(f"no spec for {instrument}: add it to instruments.SPECS")
    return SPECS[instrument]
