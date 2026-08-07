# AI search trends — research summary

**As observed:** 7 August 2026 (browser page showed 14:58 local update for Trending Now).

## Method

I reviewed Google's public **Year in Search 2025** pages for the global and US views, then checked Google's live **Trending Now** table for the US Technology category. I transcribed only values visible in those public interfaces into `ai_search_trends.csv`. The chart (`ai_search_trends.svg`) emphasizes the strongest directly observed signals: Gemini's global prominence, the absence of an explicit AI query in the visible US top five, and the one infrastructure-adjacent rising term returned by the live Technology category.

## Key insights

- **Gemini was the standout AI query:** it ranked #1 in the global 2025 Trending Searches list. In the visible global top five, it was the only clearly AI-related query.
- **AI did not dominate the visible US top five:** the US list was led by news, entertainment, consumer products, and politics; no clearly AI-related query appeared in those five.
- **The live Technology category was quiet on explicit model names:** its four returned rows were Zelda Ocarina of Time remake, NFL Sunday Ticket, cloud, and The TV App. No ChatGPT, Gemini, Claude, DeepSeek, Sora, or AI Mode row appeared in that table.
- **Adjacent infrastructure had a modest rising signal:** `cloud` showed `500+` search volume and `+75%` versus baseline, but the trend lasted only two hours. This should not be interpreted as AI-specific demand.
- **Overall pattern:** AI interest looks concentrated around a major assistant/product (Gemini) rather than broadly distributed across model names in the sampled public trending surfaces. Search attention is also highly event-driven and region-dependent.

## Caveats

Google Trends is normalized relative interest (0–100), not absolute search volume. “Top Trending” measures growth versus a comparison period, not the most-searched terms overall; low-volume queries can therefore rank highly. The live table is volatile, regional, category-filtered, and only a snapshot. The visible top-five comparisons are intentionally labeled as visible-list counts, not full rankings. Google Trends' Explore endpoint was rate-limited during collection, so this file does **not** invent time-series index values or claim a comprehensive list of all AI queries.

## Sources

- https://trends.withgoogle.com/year-in-search/2025/
- https://trends.withgoogle.com/year-in-search/2025/us/
- https://trends.google.com/trending?geo=US&hl=en-US&category=18
- https://trends.google.com/trends/about
