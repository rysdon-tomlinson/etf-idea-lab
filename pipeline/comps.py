import json
# local-listing tickers in foreign-heavy funds mapped to the US tickers used in the theme baskets
ALIAS = {
  "GRID": {"SU": "SBGSY", "ABBN": "ABBNY"},
  "SRVR": {"CLNX": "CLNXF", "RR": "RYCEY"},
  "NUKZ": {"RR": "RYCEY"},
  "ARMY": {"RR": "RYCEY", "BAB": "BCKIY", "BA": "BAESY"},
  "DICE": {"LSEG": "LNSTY"},
  "THRU": {"CNR": "CNI"},
}
def load():
    out = {}
    for line in open("comp_holdings.txt"):
        line = line.strip()
        if not line: continue
        f, asof, n, rest = line.split("|")
        al = ALIAS.get(f, {})
        h = []
        for p in rest.split(","):
            s, w = p.rsplit(":", 1)
            h.append([al.get(s, s), float(w)])
        out[f] = dict(asof=asof, n=int(n), top=h)
    return out
if __name__ == "__main__":
    d = load(); print(len(d), sorted(d))
    json.dump(d, open("comps.json", "w"), separators=(",", ":"))
