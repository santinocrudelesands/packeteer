# Point-in-time top-20 backtest (Yahoo Finance)

**Status: research implementation; no investment advice.** This repository deliberately does **not** claim to reconstruct historical top-20 constituents. Yahoo Finance's public chart API exposes historical OHLC/adjusted close and split/dividend events for a supplied ticker, but does not expose a dated historical market-cap ranking or historical index constituent snapshots. `quoteSummary`/screener market-cap fields are current/latest and are not point-in-time. Therefore a current list cannot be relabeled as historical.

## Reproducible workflow

```bash
python3 -m pt_top20.cli fetch --config config/proxy_universe.json --out data/raw
python3 -m pt_top20.cli audit --raw data/raw --out artifacts/data_quality_audit.json
python3 -m pt_top20.cli backtest --prices data/prices.csv --out artifacts
python3 -m unittest discover -s tests -v
```

The fetch command uses Yahoo's chart endpoint, retries bounded 429/5xx responses, and records request metadata. It requests both `close` and `adjclose`, dividends, splits, and timestamps. The standard-library implementation avoids unavailable optional packages. The supplied universe is only a **proxy universe** and is intentionally not asserted to be the historical top 20. Populate `data/prices.csv` from successful downloads (the fetcher writes one CSV per symbol).

Signals are computed using data through close `t`; an order created on `t` is filled at the first later trading session (`t+1` in the supplied session series), never at `t`. Moving averages are 25/100/250 trading observations. Equal-weight and inverse-volatility weighting, cash, position caps, turnover, commissions, slippage, dividends, splits, and observable missingness are supported by the backtest module. Walk-forward folds, bootstrap intervals, and sensitivity grids are produced when a data set is available.

### Limitations

* No public Yahoo endpoint found in this workflow supplies historical market-cap values or dated constituent membership. Historical top-20 reconstruction is unavailable from Yahoo alone.
* A fixed proxy list has ex-post selection/survivorship bias: every included symbol was selected because it is known/available today, while failed, acquired, delisted, or formerly large firms are absent. The **selection-exposure measure is 100% of proxy membership**; the performance impact cannot be numerically identified without historical membership and delisting-inclusive prices.
* Yahoo chart history may be revised, corporate-action adjusted, timezone/session handling can differ, and delisted symbols may be unavailable. Missing downloads are retained in the audit, not silently imputed.
* Results are not investment advice and are not a recommendation.

See `artifacts/limitations_report.md` and `artifacts/data_quality_audit.json`.
