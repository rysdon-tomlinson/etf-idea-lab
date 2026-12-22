"""Build a "which ETFs own this stock" index from the SEC's Form N-PORT data sets.

Usage: python pipeline/build_holders.py <outdir>
Writes <outdir>/etfs.json (each ETF's name, size and report date) and one shard per first
letter, <outdir>/A.json ... mapping each stock ticker to [[etf, % of fund], ...], largest first.

Sources, all free and official:
- SEC Form N-PORT quarterly data sets: every registered fund's holdings
- SEC company_tickers_mf.json: which fund series each ticker belongs to
- Nasdaq Trader symbol directory: which tickers are ETFs, and the list of US common stocks
"""
import csv, io, json, os, re, sys, time, zipfile, datetime as dt
import urllib.request, urllib.error
from collections import defaultdict, Counter

OUT = sys.argv[1] if len(sys.argv) > 1 else "holders"
os.makedirs(OUT, exist_ok=True)
# The SEC asks automated tools to identify themselves with a contact
SEC_UA = {"User-Agent": os.environ.get("SEC_UA", "ETF Idea Lab rysdon-tomlinson@users.noreply.github.com"),
          "Accept-Encoding": "identity"}
WEB_UA = {"User-Agent": "Mozilla/5.0"}
csv.field_size_limit(10**8)


def fetch(url, headers, path=None, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as r:
                if path:
                    with open(path, "wb") as f:
                        while True:
                            b = r.read(1 << 20)
                            if not b:
                                break
                            f.write(b)
                    return path
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(10 * (i + 1))
        except Exception:
            time.sleep(10 * (i + 1))
    return None


def nasdaq_lists():
    """Return (etf symbols -> name, set of common-stock symbols), Yahoo-style (BRK-B)."""
    etfs, stocks = {}, set()
    for url, symcol, etfcol, testcol in [
        ("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", 0, 6, 3),
        ("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", 3, 4, 6),
    ]:
        txt = fetch(url, WEB_UA) or ""
        for line in txt.splitlines()[1:]:
            f = line.split("|")
            if len(f) < 8 or line.startswith("File Creation") or f[testcol] != "N":
                continue
            sym = f[symcol].replace(".", "-")
            if "$" in sym:
                continue
            if f[etfcol] == "Y":
                etfs[sym] = f[1]
            else:
                stocks.add(sym)
    return etfs, stocks


def latest_zip(tmp):
    today = dt.date.today()
    y, q = today.year, (today.month - 1) // 3 + 1
    for _ in range(6):
        q -= 1
        if q == 0:
            y, q = y - 1, 4
        name = f"{y}q{q}_nport.zip"
        for base in ("https://www.sec.gov/files/dera/data/form-n-port-data-sets/",
                     "https://dcm.sec.gov/files/dera/data/form-n-port-data-sets/"):
            print("trying", base + name, flush=True)
            if fetch(base + name, SEC_UA, os.path.join(tmp, name)):
                return os.path.join(tmp, name), f"{y}q{q}"
    raise SystemExit("could not download any recent N-PORT data set")


def table(zf, key):
    """Yield dict rows from the zip member whose name matches the table key."""
    names = [n for n in zf.namelist() if os.path.basename(n).upper().split(".")[0] == key]
    if not names:
        raise SystemExit(f"table {key} not found in zip: {zf.namelist()}")
    with zf.open(names[0]) as raw:
        rd = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace"),
                        delimiter="\t", quoting=csv.QUOTE_NONE)
        head = [h.strip().upper() for h in next(rd)]
        for row in rd:
            yield dict(zip(head, row))


def pdate(s):
    s = (s or "").strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


TICK_JUNK = re.compile(r"\s+(US|UN|UW|UQ|UR|UA|UP|EQUITY|COMMON|CL|CLASS)\b.*$")


def norm_ticker(t):
    t = (t or "").strip().upper()
    if not t or t in ("N/A", "NA", "NONE", "000000000"):
        return None
    t = TICK_JUNK.sub("", t).split()[0] if t.split() else ""
    return t.replace(".", "-").replace("/", "-") or None


def main():
    tmp = "/tmp/nport"
    os.makedirs(tmp, exist_ok=True)
    etf_names, stocks = nasdaq_lists()
    print(f"{len(etf_names)} ETFs and {len(stocks)} common stocks listed", flush=True)

    mf = json.loads(fetch("https://www.sec.gov/files/company_tickers_mf.json", SEC_UA))
    f = mf["fields"]
    si, yi = f.index("seriesId"), f.index("symbol")
    series_etf = {}
    for row in mf["data"]:
        sym = str(row[yi]).upper().replace(".", "-")
        if sym in etf_names:
            series_etf.setdefault(row[si], sym)
    print(f"{len(series_etf)} fund series matched to an ETF ticker", flush=True)

    path, quarter = latest_zip(tmp)
    zf = zipfile.ZipFile(path)

    rdate = {r["ACCESSION_NUMBER"]: pdate(r.get("REPORT_DATE")) for r in table(zf, "SUBMISSION")}
    best = {}  # series -> (date, accession, net assets)
    for r in table(zf, "FUND_REPORTED_INFO"):
        sid = r.get("SERIES_ID")
        if sid not in series_etf:
            continue
        acc, d = r["ACCESSION_NUMBER"], rdate.get(r["ACCESSION_NUMBER"])
        if d and (sid not in best or d > best[sid][0]):
            try:
                na = float(r.get("NET_ASSETS") or 0)
            except ValueError:
                na = 0
            best[sid] = (d, acc, na)
    keep = {v[1]: sid for sid, v in best.items()}
    print(f"{len(keep)} ETF filings kept", flush=True)

    holds = {}  # holding id -> [accession, cusip, pct]
    for r in table(zf, "FUND_REPORTED_HOLDING"):
        acc = r["ACCESSION_NUMBER"]
        if acc not in keep or r.get("ASSET_CAT") != "EC":
            continue
        try:
            pct = float(r.get("PERCENTAGE") or 0)
        except ValueError:
            continue
        if pct > 0:
            holds[r["HOLDING_ID"]] = [acc, (r.get("ISSUER_CUSIP") or "").strip().upper(), pct, None]
    print(f"{len(holds)} common-stock positions", flush=True)

    for r in table(zf, "IDENTIFIERS"):
        h = holds.get(r.get("HOLDING_ID"))
        if not h:
            continue
        t = norm_ticker(r.get("IDENTIFIER_TICKER"))
        if t in stocks:
            h[3] = t
        elif not h[1] or h[1] in ("N/A", "000000000"):
            isin = (r.get("IDENTIFIER_ISIN") or "").strip().upper()
            if isin.startswith("US") and len(isin) == 12:
                h[1] = isin[2:11]

    # Fill missing tickers from the CUSIP that other funds tagged with a ticker
    votes = defaultdict(Counter)
    for acc, cusip, pct, t in holds.values():
        if t and cusip:
            votes[cusip][t] += 1
    cusip_t = {c: v.most_common(1)[0][0] for c, v in votes.items()}

    by_stock = defaultdict(dict)
    unmatched = 0
    for acc, cusip, pct, t in holds.values():
        t = t or cusip_t.get(cusip)
        if not t:
            unmatched += 1
            continue
        etf = series_etf[keep[acc]]
        by_stock[t][etf] = round(by_stock[t].get(etf, 0) + pct, 4)
    print(f"{len(by_stock)} stocks indexed, {unmatched} positions without a US ticker", flush=True)

    shards = defaultdict(dict)
    for t, m in by_stock.items():
        lst = sorted(([e, round(p, 3)] for e, p in m.items() if p >= 0.001), key=lambda x: -x[1])
        if lst:
            key = t[0] if t[0].isalpha() else "_"
            shards[key][t] = lst
    for k, v in shards.items():
        with open(os.path.join(OUT, f"{k}.json"), "w") as fh:
            json.dump(v, fh, separators=(",", ":"))
    etfs = {series_etf[sid]: [etf_names[series_etf[sid]], round(na), d.isoformat()]
            for sid, (d, acc, na) in best.items()}
    dates = sorted(v[2] for v in etfs.values())
    with open(os.path.join(OUT, "etfs.json"), "w") as fh:
        json.dump({"quarter": quarter, "asof": dates[len(dates) // 2] if dates else None,
                   "built": dt.date.today().isoformat(), "etfs": etfs}, fh, separators=(",", ":"))
    if len(by_stock) < 1500:
        raise SystemExit("too few stocks indexed, not publishing")
    print("done", flush=True)


if __name__ == "__main__":
    main()
