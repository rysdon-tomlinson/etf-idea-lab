# ETF Idea Lab

An interactive research tool that ranks 16 niche thematic ETF concepts and lets you build each one: choose the holdings, weighting method and position caps, then see a backtest against SPY and existing ETFs, risk statistics, fund capacity, holdings overlap with competing funds (including Tema ETFs' lineup), and scenario projections.

**Live site:** https://rysdon-tomlinson.github.io/etf-idea-lab/

## How it works

- `index.html` is the whole site: plain HTML, CSS and JavaScript, no build step. Every calculation (weights, backtests, scores, overlap, projections) runs in the browser, so every control updates the page instantly.
- `data.json` holds five years of weekly prices, liquidity and dividend data for about 190 tickers.
- `pipeline/build.py` pulls that data from Yahoo Finance. A GitHub Actions workflow (`.github/workflows/refresh.yml`) runs it on weekdays before the open, at midday and after the close, and commits the new `data.json`.
- `pipeline/universe.py` defines each theme's holdings, purity estimates and comparison funds. `pipeline/themes_meta.py` holds the fund names, proposed tickers and theses. `pipeline/comp_holdings.txt` lists the top holdings of 40 existing ETFs used for the overlap scan, with as-of dates.

## Notes

Backtests apply today's holdings to past prices, which flatters results. Purity figures are my estimates from company segment reporting. Proposed tickers have not been checked for availability.

Independent student project by Rysdon Tomlinson, Kansas State University. Not affiliated with or endorsed by Tema ETFs or any fund sponsor. Not investment advice.
