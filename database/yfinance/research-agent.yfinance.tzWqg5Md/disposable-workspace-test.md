# Disposable-workspace test: AAPL daily close

- **Ticker:** AAPL
- **Date:** 2026-08-07
- **Close:** $313.33 USD
- **Data-retrieval method:** Python 3 workflow using `yfinance` 1.5.2. The requested `yf.Ticker("AAPL").history(period="10d", interval="1d", auto_adjust=False)` call was rate-limited by Yahoo Finance (HTTP 429); recovery fetched the most recent row’s `Close/Last` from Nasdaq’s public historical endpoint: https://api.nasdaq.com/api/quote/AAPL/historical?assetclass=stocks.
- **As-of timestamp:** 2026-08-10T14:55:28Z
- **Limitation:** The yfinance/Yahoo Finance retrieval was unavailable due to rate limiting, so the close is a Nasdaq fallback rather than a yfinance result. Market data may be delayed or revised, and the latest returned trading session may not be the current calendar day.
