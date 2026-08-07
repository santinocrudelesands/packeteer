# Limitations and data provenance

## Verified scope (2025-02-20)
Yahoo Finance Chart API (`https://query1.finance.yahoo.com/v8/finance/chart/{symbol}`) supplies dated OHLCV and, when Yahoo has them, dividend/split events. It does **not** expose a daily point-in-time market-cap ranking or a historical constituent-membership archive. Yahoo quote metadata market cap is current/point-in-time-at-request, not a historical series. Consequently historical top-20 constituents are unavailable from Yahoo alone.

## Proxy and bias quantification
The requested ranking is not reconstructed. This run uses a fixed, manually specified 20-symbol proxy. Thus 20/20 (100%) requested membership observations are unavailable, and all 10 years of eligible observations are exposed to survivorship/look-ahead selection. The exact return bias is not identifiable without the missing historical universe and delisting return series; any numeric “historical top 20” result would be false precision. A defensible bound requires an external PIT vendor/archive. Compare proxy outputs only as conditional fixed-universe research.

## Mechanics
Adjusted close drives total-return signals; raw OHLC, volume, dividends, and splits are retained separately. Signals are calculated after close(t) and orders fill at open(t+1), never same-day. Missing observations are not forward-filled for execution; observed dates define the calendar. Equal weight and inverse trailing-volatility variants include 10% name cap, commissions 5bp, and slippage 5bp. No reliable delisted-symbol recovery is claimed. Benchmark and true top-20 comparison are unavailable until PIT constituents and a benchmark series are supplied.

The demo is synthetic and must not be interpreted as market evidence. Yahoo HTTP errors/rate limits are recorded in `data_quality.json`. This is not investment advice.
