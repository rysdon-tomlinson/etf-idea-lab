"""Pull weekly price history for every common stock listed on a US exchange.

Usage: python pipeline/build_all.py <outdir>
Writes <outdir>/index.json (search list: symbol, name, exchange) and one small
<outdir>/<SYMBOL>.json per stock. The page loads a stock's file only when someone adds it to an idea.
Runs once a day after the close; the 190 stocks in the 16 themes refresh separately and more often.
"""
import json, os, re, sys, time, datetime as dt
import urllib.request, urllib.parse, urllib.error

OUT = sys.argv[1] if len(sys.argv) > 1 else "stocks"
os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0"}
LISTS = {
    "nasdaq": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "other": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
}
EXCH = {"A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "V": "IEX"}
# Leave out everything that is not a common share (ADRs of common stock stay in)
SKIP = re.compile(r"\b(warrants?|rights?|units?|preferred|pfd|notes?|debentures?|trust preferred|"
                  r"subordinated|depositary shares,? each|% series|percent)\b|\d+(\.\d+)?%", re.I)


def get(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(20 if e.code == 429 else 3 * (i + 1))
        except Exception:
            time.sleep(3 * (i + 1))
    return None


def symbols():
    out = {}
    txt = get(LISTS["nasdaq"])
    for line in txt.splitlines()[1:]:
        f = line.split("|")
        if len(f) < 8 or line.startswith("File Creation"):
            continue
        sym, name, test, etf = f[0], f[1], f[3], f[6]
        if test == "N" and etf == "N" and not SKIP.search(name):
            out[sym] = (name, "Nasdaq")
    txt = get(LISTS["other"])
    for line in txt.splitlines()[1:]:
        f = line.split("|")
        if len(f) < 8 or line.startswith("File Creation"):
            continue
        sym, name, ex, etf, test = f[3], f[1], f[2], f[4], f[6]
        if test == "N" and etf == "N" and "$" not in sym and not SKIP.search(name):
            out[sym] = (name, EXCH.get(ex, ex))
    # Yahoo writes class shares with a dash: BRK.B -> BRK-B
    return {s.replace(".", "-"): v for s, v in out.items()}


def fri(ts):
    d = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()
    return d + dt.timedelta(days=4 - d.weekday())


def pull(sym):
    q = urllib.parse.urlencode({"range": "5y", "interval": "1wk", "events": "div,split", "includeAdjustedClose": "true"})
    raw = get(f"https://query2.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?{q}")
    if not raw:
        return None
    res = (json.loads(raw).get("chart") or {}).get("result")
    if not res:
        return None
    r = res[0]
    ts = r.get("timestamp") or []
    if len(ts) < 13:
        return None
    qd = r["indicators"]["quote"][0]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose") or qd["close"]
    weeks = {}
    for t, a, c, v in zip(ts, adj, qd["close"], qd["volume"]):
        a = a if a is not None else c
        if a is not None:
            weeks[fri(t)] = (a, c, v or 0)
    if len(weeks) < 13:
        return None
    k0, k1 = min(weeks), max(weeks)
    n = (k1 - k0).days // 7 + 1
    px = [None] * n
    for k, (a, c, v) in weeks.items():
        px[(k - k0).days // 7] = round(a, 4)
    recent = sorted(c * v / 5 for k, (a, c, v) in weeks.items() if c and (k1 - k).days < 91)
    now = time.time()
    divs = (r.get("events") or {}).get("dividends") or {}
    last = r["meta"].get("regularMarketPrice") or weeks[k1][1]
    div12 = sum(d["amount"] for d in divs.values() if d["date"] > now - 365 * 86400)
    return {"k0": k0.isoformat(), "px": px, "last": last,
            "adv": recent[len(recent) // 2] if recent else None,
            "dy": round(div12 / last, 5) if last and div12 else 0, "first": k0.isoformat()}


def main():
    syms = symbols()
    print(f"{len(syms)} common stocks listed", flush=True)
    index, ok, t0 = [], 0, time.time()
    for i, (s, (name, ex)) in enumerate(sorted(syms.items())):
        try:
            d = pull(s)
        except Exception:
            d = None
        if d:
            d.update(t=s, name=name, ex=ex)
            with open(os.path.join(OUT, f"{s}.json"), "w") as f:
                json.dump(d, f, separators=(",", ":"))
            index.append([s, name, ex])
            ok += 1
        if i % 500 == 0:
            print(f"{i}/{len(syms)} done, {ok} saved, {int(time.time() - t0)}s", flush=True)
        time.sleep(0.25)
    print(f"saved {ok} of {len(syms)}", flush=True)
    if ok < 3000:
        print("too few stocks saved, not publishing this run")
        sys.exit(1)
    with open(os.path.join(OUT, "index.json"), "w") as f:
        json.dump(index, f, separators=(",", ":"))


if __name__ == "__main__":
    main()
