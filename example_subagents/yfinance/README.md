# PIT top-20 market-cap backtest (Yahoo Finance)

This repository intentionally does **not** claim to reconstruct a historical top-20 universe. Yahoo Finance Chart API provides historical OHLCV, corporate actions, and current metadata, but does not provide a downloadable point-in-time daily market-cap ranking or historical index constituents. Yahoo's quoteSummary/`marketCap` is a current/fundamental field, not a dated historical constituent series. The Yahoo UI's historical pages do not supply a point-in-time membership archive. Therefore this project implements a fixed-symbol proxy and labels every output accordingly.

## Reproduce

No third-party Python dependencies are required:

```bash
python3 -m top20_backtest --demo --out artifacts
# real attempt (Yahoo may rate-limit; raw responses are never silently treated as data):
python3 -m top20_backtest --download --out artifacts --symbols config/proxy_universe.txt
python3 -m pytest -q
```

The demo uses deterministic synthetic prices solely to validate mechanics. The real downloader uses Yahoo's chart endpoint and writes an audit; a failed/rate-limited request is an explicit unavailable-data result. Replace the proxy symbols with a reviewed, timestamped universe; do not use the generated proxy as historical constituents.

Outputs include `limitations.md`, `data_quality.json`, `trades.jsonl`, `equity.csv`, `metrics.json`, `drawdown.svg`, and `run_manifest.json`.

Method: adjusted close is used for total-return signal/backtest; raw close, dividends, and splits are separately retained/audited. Signals use data through close(t), and orders fill at the next available session's open, with cash, commissions, slippage, turnover, and a 10% per-name position cap. Equal-weight and inverse-volatility variants are included. This is research software, not investment advice.
