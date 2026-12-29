"""Two current-data screens (no backtest): ownership up + debt down, and block deal + strong fundamentals.
Company data is read from screener.in pages, block deals from NSE. For personal use; check both sites' terms.
  python -m lab.screens                 run both screens
  python -m lab.screens test RELIANCE   show what was read for one stock"""
import html, json, re, sys, time, urllib.parse
from datetime import timedelta

from sm import market as M
from sx import universe as U
from . import bars as B
from . import swing as S
from . import swing_live as W

CFG = json.loads((M.DATA.parent / "screens.json").read_text(encoding="utf-8"))
OUT = M.DATA / "screens.json"
CACHE = M.DATA / "screens_cache"
HOLDERS = ("promoters", "foreign_institutions", "domestic_institutions", "public")


def fetch(url):
    for wait in (2, 30, 90):
        time.sleep(wait)                      # polite: never faster than one request every 2 s
        try:
            return M.get(url, 30).decode("utf-8", "replace")
        except Exception as e:
            err = e
            if getattr(e, "code", 0) == 404:
                break
    raise err


def num(s):
    try:
        return float(s.replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


def text(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def table(page, sec):
    """(column headings, {row name: values}) of the first table after id=sec."""
    i = page.find(f'id="{sec}"')
    m = re.search(r"<table.*?</table>", page[i:], re.S) if i >= 0 else None
    if not m:
        return [], {}
    heads, rows = [], {}
    for tr in re.findall(r"<tr.*?</tr>", m.group(0), re.S):
        cells = [text(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
        if len(cells) < 2:
            continue
        if not heads:
            heads = cells[1:]
        else:
            rows[cells[0].rstrip(" +").strip()] = [num(c) for c in cells[1:]]
    return heads, rows


def parse(page):
    pe = re.search(r'Stock P/E.*?class="number">([^<]*)<', page, re.S)
    cid = re.search(r'data-company-id="(\d+)"', page)
    _, q = table(page, "quarters")
    bh, b = table(page, "balance-sheet")
    sh, s = table(page, "quarterly-shp")
    eps = [x for x in q.get("EPS in Rs", [])]
    ttm = prev = None
    if len(eps) >= 8 and None not in eps[-8:]:
        ttm, prev = sum(eps[-4:]), sum(eps[-8:-4])
    debt = b.get("Borrowings", [])
    cap, res = b.get("Equity Capital", []), b.get("Reserves", [])
    eq = cap[-1] + res[-1] if cap and res and None not in (cap[-1], res[-1]) else None
    own = {k: s[k] for k in ("Promoters", "FIIs", "DIIs") if len(s.get(k, [])) >= 3 and None not in (s[k][-1], s[k][-3])}
    return {"id": cid.group(1) if cid else None, "pe": num(pe.group(1)) if pe else None, "eps": ttm, "eps_prev": prev,
            "bank": "Deposits" in b,
            "debt": debt[-1] if debt else None, "debt_prev": debt[-2] if len(debt) > 1 else None,
            "debt_dates": bh[-2:], "de": debt[-1] / eq if debt and debt[-1] is not None and eq and eq > 0 else None,
            "promoter": s.get("Promoters", [None])[-1], "shp_dates": sh[-3::2],
            "own_change": {k: round(v[-1] - v[-3], 2) for k, v in own.items()}}


def company(sym):
    CACHE.mkdir(exist_ok=True)
    p = CACHE / f"{sym}.json"
    if p.exists() and time.time() - p.stat().st_mtime < 7 * 86400:
        return json.loads(p.read_text())
    base = f"https://www.screener.in/company/{urllib.parse.quote(sym)}/"
    d = parse(fetch(base + "consolidated/"))
    if d["debt"] is None or d["eps"] is None:            # no consolidated figures
        d = parse(fetch(base))
    if d["pe"] is None and not d["own_change"] and d["debt"] is None:
        raise ValueError("page not understood")
    p.write_text(json.dumps(d))
    return d


def screen_a(d):
    up = {k: v for k, v in d["own_change"].items() if v > 0.05}
    ok = up and d["debt"] is not None and d["debt_prev"] is not None and d["debt"] < d["debt_prev"]
    if ok:
        return (", ".join(f"{k} +{v}" for k, v in up.items())
                + f"; debt {d['debt_prev']:,.0f} → {d['debt']:,.0f} cr ({' to '.join(d['debt_dates'])})")


def fundamentals(d):
    return bool(d["pe"] and 0 < d["pe"] < CFG["max_pe"]
                and d["eps"] is not None and d["eps"] > 0 and d["eps"] > d["eps_prev"]
                and d["de"] is not None and d["de"] < CFG["max_debt_equity"]
                and (d["promoter"] or 0) > CFG["min_promoter"])


def big_holders(cid):
    """Named investors (1%+) holding now, or added over two quarters."""
    found = {}
    for kind in HOLDERS:
        rows = json.loads(fetch(f"https://www.screener.in/api/3/{cid}/investors/{kind}/quarterly/"))
        for name, v in rows.items():
            words = name.lower().split()
            if not any(all(w in words for w in b.split()) for b in CFG["big_investors"]):
                continue
            hist = [num(str(x)) for k, x in v.items() if re.match(r"[A-Z][a-z]{2} \d{4}$", k)]
            if hist and hist[-1]:
                before = hist[-3] if len(hist) >= 3 else None
                found[name] = f"{name} {hist[-1]}%" + (" (added)" if before and hist[-1] > before else "")
    return list(found.values())


def block_buys():
    end = M.now_ist()
    start = end - timedelta(days=CFG["block_deal_days"])
    url = ("https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType=block_deals"
           f"&from={start:%d-%m-%Y}&to={end:%d-%m-%Y}")
    out = {}
    for r in json.loads(fetch(url))["data"]:
        if str(r.get("BD_BUY_SELL", "")).upper() == "BUY":
            out.setdefault(r["BD_SYMBOL"], []).append(f"{r.get('BD_DT_DATE')}: {r.get('BD_CLIENT_NAME')}")
    return out


def trend(sym, nifty):
    """Chart series if the stock passes the trend rule on its daily bars, else None."""
    d = B.load(sym, "1d")
    if d is None or len(d) < 260:
        return None
    d = d[d.volume > 0]
    d = d[~d.index.duplicated(keep="last")]
    f = S.features(d, nifty)
    if not f["uptrend3"][-1]:
        return None
    line = lambda k: [round(float(x), 2) for x in f[k][-250::3]] + [round(float(f[k][-1]), 2)]
    return {"close": line("c"), "sma50": line("sma50"), "sma200": line("sma200"), "date": str(f["date"][-1])}


def card(sym, why, chart):
    """A result row, only if PEG < 1."""
    v = W.peg(sym)
    if v is not None and v < 1:
        return {"sym": sym, "why": why, "peg": v, **chart}


def main():
    res = {"run": f"{M.now_ist():%d %b %Y %H:%M}", "a": [], "b": [], "notes": []}
    uni = U.nifty500()
    nifty = S.nifty_table()
    done, failed = {}, 0

    def get(sym):
        if sym not in done:
            done[sym] = company(sym)
        return done[sym]

    for n, (sym, meta) in enumerate(sorted(uni.items())):
        if n % 25 == 0:
            print(f"screen A: {n}/{len(uni)}", flush=True)
        if meta["industry"] == "Financial Services":
            continue
        try:
            chart = trend(sym, nifty)               # local check first: far fewer web requests
            if not chart:
                continue
            d = get(sym)
            why = not d["bank"] and screen_a(d)
            row = why and card(sym, why, chart)
            if row:
                res["a"].append(row)
        except Exception as e:
            failed += 1
            print(f"  skip {sym}: {e}")
    if failed:
        res["notes"].append(f"Screen A: {failed} stocks could not be read.")
    try:
        deals = block_buys()
        print(f"screen B: {len(deals)} stocks with block buys")
        for sym, buys in deals.items():
            if uni.get(sym, {}).get("industry") == "Financial Services":
                continue
            try:
                chart = trend(sym, nifty)
                if not chart:
                    continue
                d = get(sym)
                if d["bank"] or not fundamentals(d):
                    continue
                big = big_holders(d["id"])
                row = big and card(sym, f"P/E {d['pe']}, D/E {d['de']:.2f}, promoter {d['promoter']}%; "
                                   f"{', '.join(big)}; block buy {buys[-1]}", chart)
                if row:
                    res["b"].append(row)
            except Exception as e:
                res["notes"].append(f"Screen B: could not check {sym} ({e}).")
    except Exception as e:
        res["notes"].append(f"Screen B did not run: NSE block deals failed ({e}).")
    OUT.write_text(json.dumps(res))
    print(f"done: A {len(res['a'])}, B {len(res['b'])}", *res["notes"], sep="\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["test"]:
        d = company(sys.argv[2].upper())
        print(json.dumps(d, indent=1), "\nbig investors:", big_holders(d["id"]))
    else:
        main()
