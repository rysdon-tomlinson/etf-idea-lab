"""Pull market data from Yahoo Finance and write data.json for the ETF Idea Lab page.

Usage: python3 build.py [outdir]
Everything analytical (backtests, scores, weights) is computed in the page so the sliders stay live;
this script only gathers and compacts the data.
"""
import json, sys, time, math, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.parse

from universe import THEMES, TEMA_FUNDS, BENCH
from themes_meta import META

import os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
UA = {"User-Agent": "Mozilla/5.0"}


UA.update({"Accept": "application/json,text/plain,*/*", "Accept-Language": "en-US,en;q=0.9",
           "Referer": "https://finance.yahoo.com/", "Origin": "https://finance.yahoo.com"})


def get_json(url, tries=3):
    last = None
    for i in range(tries):
        if i % 2:  # alternate hosts on retry
            url = url.replace("query1.", "query2.") if "query1." in url else url.replace("query2.", "query1.")
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # 429 rate limits, transient errors
            last = e
            time.sleep(2 * (i + 1))
    raise last


def chart(sym):
    host = "query1" if hash(sym) % 2 else "query2"
    q = urllib.parse.urlencode({"range": "5y", "interval": "1d", "events": "div,split", "includeAdjustedClose": "true"})
    j = get_json(f"https://{host}.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?{q}")
    res = j["chart"]["result"][0]
    ts = res.get("timestamp") or []
    q0 = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q0["close"]
    meta = res["meta"]
    divs = (res.get("events") or {}).get("dividends") or {}
    return dict(sym=sym, ts=ts, adj=adj, close=q0["close"], vol=q0["volume"], meta=meta, divs=divs)


def week_key(t):
    d = dt.datetime.utcfromtimestamp(t).date()
    return (d + dt.timedelta(days=4 - d.weekday())).isoformat()  # Friday of that week


def main():
    tickers = set(BENCH) | {"^IRX"}
    for th in THEMES:
        tickers |= {h for h, _ in th["holdings"]}
        tickers |= set(th["comps"])
    tickers |= set(TEMA_FUNDS)
    tickers = sorted(tickers)

    raw, failed = {}, []
    errors = {}
    for t in tickers:  # one at a time with a pause, to stay under Yahoo's rate limit
        try:
            raw[t] = chart(t)
        except Exception as e:
            failed.append(t)
            errors[t] = str(e)[:80]
        time.sleep(0.4)
        if len(raw) + len(failed) == 3 and not raw:
            print("first 3 tickers all failed:", errors, flush=True)
            sys.exit(1)
    if errors:
        print("first errors:", list(errors.items())[:5], flush=True)
    if len(raw) < 150:
        print(f"tickers {len(tickers)} ok {len(raw)}: too few loaded, keeping the previous data.json")
        sys.exit(1)
    if "SPY" not in raw:
        print(f"tickers {len(tickers)} ok {len(raw)} failed {len(failed)}: SPY missing, nothing written")
        sys.exit(1)

    # Weekly grid: Friday-anchored week ending dates, last close of each week
    spy = raw["SPY"]
    weeks = sorted({week_key(t) for t in spy["ts"]})
    # last 5 years of weeks
    widx = {w: i for i, w in enumerate(weeks)}

    px, info = {}, {}
    now = time.time()
    for t, r in raw.items():
        ser = [None] * len(weeks)
        for ts, a, c in zip(r["ts"], r["adj"], r["close"]):
            a = a if a is not None else c  # Yahoo sometimes leaves adjclose blank
            if a is None:
                continue
            k = week_key(ts)
            if k in widx:
                ser[widx[k]] = round(a, 4)
        px[t] = ser
        m = r["meta"]
        closes = [(ts, c, v) for ts, c, v in zip(r["ts"], r["close"], r["vol"]) if c is not None]
        last3m = [c * (v or 0) for ts, c, v in closes if ts > now - 91 * 86400]
        last3m.sort()
        adv = last3m[len(last3m) // 2] if last3m else None  # median daily dollar volume
        lastp = m.get("regularMarketPrice") or (closes[-1][1] if closes else None)
        prev = closes[-2][1] if len(closes) > 1 else None
        div12 = sum(d["amount"] for d in r["divs"].values() if d["date"] > now - 365 * 86400)
        info[t] = dict(
            name=m.get("longName") or m.get("shortName") or t,
            cur=m.get("currency"), ex=m.get("fullExchangeName") or m.get("exchangeName"),
            last=lastp, chg1d=(lastp / prev - 1) if (lastp and prev) else None,
            adv=adv, dy=(div12 / lastp) if (lastp and div12) else 0,
            hi52=m.get("fiftyTwoWeekHigh"), lo52=m.get("fiftyTwoWeekLow"),
            first=dt.datetime.utcfromtimestamp(closes[0][0]).date().isoformat() if closes else None,
        )

    # label the last (possibly partial) week with its actual last trading day, not the coming Friday
    last_ts = max(t for t, c in zip(spy["ts"], spy["close"]) if c is not None)
    weeks[-1] = dt.datetime.utcfromtimestamp(last_ts).date().isoformat()
    rf = (info.get("^IRX") or {}).get("last")
    themes = []
    for th in THEMES:
        m = META[th["id"]]
        themes.append(dict(id=th["id"], name=th["name"], bucket=th["bucket"], ticker=m["ticker"],
                           fund=m["fund"], thesis=m["thesis"], comps=th["comps"],
                           holdings=[dict(t=h, purity=p) for h, p in th["holdings"]]))

    out = dict(
        updated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        asof=weeks[-1], weeks=weeks, px=px, info=info, rf=(rf / 100) if rf else 0.04,
        themes=themes, tema=TEMA_FUNDS, failed=failed,
        funds=json.load(open(f"{HERE}/comps.json")),
    )
    with open(f"{OUT}/data.json", "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"tickers {len(tickers)} ok {len(raw)} failed {failed} weeks {len(weeks)} asof {weeks[-1]}")


if __name__ == "__main__":
    main()
