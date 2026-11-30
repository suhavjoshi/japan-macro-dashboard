#!/usr/bin/env python3
"""
Japan Macro Dashboard - data refresh.

Pulls every series straight from its primary/official source, applies the
documented transformations, and writes:

  docs/data/dashboard.json      all series + metadata (read by the dashboard)
  docs/data/series/<id>.csv     one tidy CSV per series (for verification)
  docs/data/refresh_log.csv     one row per series per run (refresh evidence)
  docs/index.html               the dashboard, rebuilt with the data embedded

Standard library only - no pip install needed.

Usage:
  python scripts/refresh.py                  # live run (used by GitHub Actions)
  python scripts/refresh.py --fixtures DIR   # offline test using saved responses
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
DATA = os.path.join(DOCS, "data")
TEMPLATE = os.path.join(ROOT, "scripts", "template.html")

SAMPLE_START = date(2016, 1, 1)  # ~10 years: NIRP (Jan-2016), YCC, 2022 yen slide, 2024 exit
JST = timezone(timedelta(hours=9))
UA = "JapanMacroDashboard/1.0 (student project; GitHub Actions)"

BOJ_API = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
MOF_HIST = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv"
MOF_CURR = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
OECD_API = "https://sdmx.oecd.org/public/rest/data"
NYFED_API = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"

FIXTURES: str | None = None


# --------------------------------------------------------------------------- HTTP
def http_get(url: str, fixture: str, retries: int = 3) -> str:
    """GET a URL (or read a saved fixture when testing offline)."""
    if FIXTURES:
        with open(os.path.join(FIXTURES, fixture), encoding="utf-8") as f:
            return f.read()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            for enc in ("utf-8-sig", "shift_jis", "latin-1"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"GET failed after {retries} tries: {url} ({last})")


def num(x):
    try:
        v = float(x)
        return v if v == v else None  # drop NaN
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------- source readers
def boj(db: str, code: str, start: str, fixture: str) -> tuple[list[tuple[str, float]], dict]:
    """Bank of Japan Time-Series Data Search API (Code API, JSON, English)."""
    q = urllib.parse.urlencode({"format": "json", "lang": "en", "db": db, "code": code, "startDate": start})
    url = f"{BOJ_API}?{q}"
    js = json.loads(http_get(url, fixture))
    if str(js.get("STATUS")) != "200":
        raise RuntimeError(f"BoJ API status {js.get('STATUS')}: {js.get('MESSAGE')}")
    s = js["RESULTSET"][0]
    dates, vals = s["VALUES"]["SURVEY_DATES"], s["VALUES"]["VALUES"]
    out = []
    for d, v in zip(dates, vals):
        d = str(d)
        iso = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else f"{d[:4]}-{d[4:6]}"
        if num(v) is not None:
            out.append((iso, float(v)))
    meta = {"source_url": url, "source_name": s.get("NAME_OF_TIME_SERIES"),
            "source_unit": s.get("UNIT"), "source_last_update": str(s.get("LAST_UPDATE"))}
    return out, meta


def mof_jgb(tenors=("2Y", "10Y")) -> tuple[dict[str, list], dict]:
    """Ministry of Finance JGB benchmark yields: historical file + current-month file."""
    series = {t: {} for t in tenors}
    for url, fx in ((MOF_HIST, "mof_hist.csv"), (MOF_CURR, "mof_curr.csv")):
        rows = list(csv.reader(io.StringIO(http_get(url, fx))))
        hdr_i = next(i for i, r in enumerate(rows) if r and r[0].strip() == "Date")
        hdr = [h.strip() for h in rows[hdr_i]]
        for r in rows[hdr_i + 1:]:
            if not r or "/" not in r[0]:
                continue
            try:
                y, m, d = (int(p) for p in r[0].strip().split("/"))
            except ValueError:
                continue
            iso = f"{y:04d}-{m:02d}-{d:02d}"
            if iso < SAMPLE_START.isoformat():
                continue
            for t in tenors:
                v = num(r[hdr.index(t)])
                if v is not None:
                    series[t][iso] = v  # current-month file overrides any overlap
    out = {t: sorted(series[t].items()) for t in tenors}
    return out, {"source_url": MOF_CURR + "  +  " + MOF_HIST}


def oecd(flow: str, key: str, start: str, fixture: str) -> tuple[dict[str, list], str]:
    """OECD Data Explorer SDMX REST API, csvfile format. Returns {series_key: [(period, value)]}."""
    url = f"{OECD_API}/{flow}/{key}?startPeriod={start}&format=csvfile"
    rd = csv.DictReader(io.StringIO(http_get(url, fixture)))
    out: dict[str, dict] = {}
    for r in rd:
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        v = num(r.get("OBS_VALUE"))
        if v is None:
            continue
        # identify the series by the dimensions we query on
        sk = r.get("EXPENDITURE") if "DF_PRICES" in flow else r.get("TRANSFORMATION")
        out.setdefault(sk, {})[r["TIME_PERIOD"]] = v
    return {k: sorted(v.items()) for k, v in out.items()}, url


def nyfed_effr(fixture_prefix: str = "nyfed") -> tuple[list, dict]:
    """Federal Reserve Bank of New York - Effective Federal Funds Rate, pulled one year at a time."""
    obs: dict[str, float] = {}
    today = datetime.now(timezone.utc).date()
    for yr in range(SAMPLE_START.year, today.year + 1):
        q = urllib.parse.urlencode({"startDate": f"{yr}-01-01", "endDate": f"{yr}-12-31"})
        url = f"{NYFED_API}?{q}"
        try:
            txt = http_get(url, f"{fixture_prefix}_{yr}.json")
        except FileNotFoundError:
            continue  # offline fixtures only cover some years
        for r in json.loads(txt).get("refRates", []):
            v = num(r.get("percentRate"))
            if v is not None:
                obs[r["effectiveDate"]] = v
    return sorted(obs.items()), {"source_url": f"{NYFED_API}?startDate=YYYY-01-01&endDate=YYYY-12-31"}


# ------------------------------------------------------------------ transformations
def yoy(index_obs: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Year-over-year % change of a monthly index: 100 * (I_t / I_{t-12} - 1)."""
    d = dict(index_obs)
    out = []
    for p, v in index_obs:
        y, m = int(p[:4]), int(p[5:7])
        prev = d.get(f"{y-1:04d}-{m:02d}")
        if prev:
            out.append((p, round(100 * (v / prev - 1), 2)))
    return out


def monthly_avg(daily: list[tuple[str, float]]) -> dict[str, float]:
    acc: dict[str, list] = {}
    for d, v in daily:
        acc.setdefault(d[:7], []).append(v)
    return {m: sum(v) / len(v) for m, v in acc.items()}


def from_start(obs, start=SAMPLE_START.isoformat()):
    return [(p, v) for p, v in obs if p >= start[: len(p)]]


# ------------------------------------------------------------------------- pipeline
def build() -> dict:
    s0m = SAMPLE_START.strftime("%Y%m")
    series, status = {}, {}

    def add(sid, label, obs, unit, freq, source, url, transform, extra=None):
        obs = from_start(sorted(obs))
        if not obs:
            raise RuntimeError(f"{sid}: no observations returned")
        series[sid] = {"id": sid, "label": label, "unit": unit, "frequency": freq, "source": source,
                       "source_url": url, "transformation": transform,
                       "latest_period": obs[-1][0], "latest_value": obs[-1][1],
                       "first_period": obs[0][0], "n_obs": len(obs),
                       "data": [[p, v] for p, v in obs], **(extra or {})}

    def task(name, fn):
        try:
            fn()
            status[name] = "ok"
        except Exception as e:  # noqa: BLE001
            status[name] = f"FAILED: {e}"
            print(f"[warn] {name}: {e}", file=sys.stderr)

    # 1. BoJ policy-relevant short rate
    def t_call():
        obs, m = boj("FM01", "STRDCLUCON", s0m, "boj_fm01.json")
        add("jp_call", "Japan: uncollateralized overnight call rate (avg)", obs, "% per annum", "Daily (business days)",
            "Bank of Japan, Time-Series Data Search (FM01: STRDCLUCON)", m["source_url"],
            "None (level). This is the BoJ's operating target for monetary policy.", {"source_meta": m})
    task("BoJ call rate", t_call)

    # 2. US effective fed funds rate
    def t_effr():
        obs, m = nyfed_effr()
        add("us_effr", "US: effective federal funds rate", obs, "% per annum", "Daily (business days)",
            "Federal Reserve Bank of New York, Reference Rates API (EFFR)", m["source_url"], "None (level).")
    task("NY Fed EFFR", t_effr)

    # 3. USD/JPY
    def t_fx():
        obs, m = boj("FM08", "FXERD04", s0m, "boj_fm08.json")
        add("usdjpy", "USD/JPY spot rate, 17:00 JST, Tokyo market", obs, "Yen per US dollar", "Daily (business days)",
            "Bank of Japan, Time-Series Data Search (FM08: FXERD04)", m["source_url"],
            "None (level). Quotation: JPY per 1 USD (indirect for Japan) - a RISE means the yen WEAKENS.",
            {"source_meta": m})
    task("BoJ USD/JPY", t_fx)

    # 4. Real (and nominal) effective exchange rates
    def t_reer():
        obs_r, m = boj("FM09", "FX180110002", s0m, "boj_fm09_real.json")
        obs_n, mn = boj("FM09", "FX180110001", s0m, "boj_fm09_nom.json")
        add("jp_reer", "Yen real effective exchange rate", obs_r, "Index, CY2020 = 100", "Monthly",
            "Bank of Japan, Time-Series Data Search (FM09: FX180110002)", m["source_url"],
            "None (index as published, 2020 = 100). A RISE means the yen STRENGTHENS (opposite of USD/JPY).",
            {"source_meta": m})
        add("jp_neer", "Yen nominal effective exchange rate", obs_n, "Index, CY2020 = 100", "Monthly",
            "Bank of Japan, Time-Series Data Search (FM09: FX180110001)", mn["source_url"],
            "None (index as published, 2020 = 100).", {"source_meta": mn})
    task("BoJ effective FX", t_reer)

    # 5. JGB yields
    def t_jgb():
        out, m = mof_jgb()
        add("jgb10", "10-year JGB yield", out["10Y"], "% per annum", "Daily (business days)",
            "Ministry of Finance Japan, JGB Interest Rate (benchmark yields)", m["source_url"], "None (level).")
        add("jgb2", "2-year JGB yield", out["2Y"], "% per annum", "Daily (business days)",
            "Ministry of Finance Japan, JGB Interest Rate (benchmark yields)", m["source_url"], "None (level).")
    task("MOF JGB yields", t_jgb)

    # 6. CPI (OECD, COICOP 2018 dataset). Plot the published y/y rates (they match the Statistics
    #    Bureau's official 2025-base figures); also pull the index and recompute y/y as a cross-check.
    def t_cpi():
        flow = "OECD.SDD.TPS,DSD_PRICES_COICOP2018@DF_PRICES_C2018_ALL,1.0"
        start = f"{SAMPLE_START.year - 1}-01"
        pub, url = oecd(flow, "JPN.M.N.CPI.PA._T+_TXCP01_NRG.N.GY", SAMPLE_START.strftime("%Y-%m"), "oecd_cpi_gy.csv")
        idx, url_ix = oecd(flow, "JPN.M.N.CPI.IX._T+_TXCP01_NRG.N._Z", start, "oecd_cpi.csv")
        for code, sid, lab in (("_T", "cpi_headline", "CPI inflation, all items"),
                               ("_TXCP01_NRG", "cpi_core", "CPI inflation, excl. food & energy")):
            published = pub.get(code) or []
            computed = dict(yoy(idx.get(code) or []))
            diffs = [abs(v - computed[p]) for p, v in published if p in computed]
            add(sid, lab, published, "% change, year over year", "Monthly",
                "OECD Consumer Price Indices (source: Statistics Bureau of Japan, MIC)", url,
                "Year-over-year % change as published (official basis, 1 decimal). Cross-check: recomputed as "
                "100 x (I_t / I_t-12 - 1) from the OECD index (2015 = 100); "
                f"max gap {max(diffs):.2f} pp, mean {sum(diffs)/len(diffs):.2f} pp (index rebasing/rounding)." if diffs else
                "Year-over-year % change as published.",
                {"crosscheck_index_url": url_ix,
                 "crosscheck_latest_computed": [published[-1][0], computed.get(published[-1][0])] if published else None})
    task("OECD CPI", t_cpi)

    # 7. Real GDP growth (OECD Quarterly National Accounts)
    def t_gdp():
        flow = "OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD,1.1"
        out, url = oecd(flow, "Q.Y.JPN.S1.S1.B1GQ._Z._Z._Z.PC.L.G1+GY.T0102", f"{SAMPLE_START.year}-Q1", "oecd_gdp.csv")
        add("gdp_qoq", "Real GDP growth, quarter over quarter", out.get("G1", []), "% change, q/q, seasonally adjusted",
            "Quarterly", "OECD Quarterly National Accounts (source: Cabinet Office, ESRI)", url,
            "As published by OECD: % change on previous quarter, chain-linked volume, seasonally adjusted (not annualized).")
        add("gdp_yoy", "Real GDP growth, year over year", out.get("GY", []), "% change, y/y",
            "Quarterly", "OECD Quarterly National Accounts (source: Cabinet Office, ESRI)", url,
            "As published by OECD: % change on same quarter of previous year, chain-linked volume.")
    task("OECD GDP", t_gdp)

    # Derived: US - Japan short-rate differential (monthly averages of the two daily series)
    def t_spread():
        a, b = series["us_effr"]["data"], series["jp_call"]["data"]
        ma, mb = monthly_avg(a), monthly_avg(b)
        obs = [(m, round(ma[m] - mb[m], 3)) for m in sorted(set(ma) & set(mb))]
        add("spread", "US-Japan short-rate differential", obs, "Percentage points", "Monthly",
            "Derived from NY Fed EFFR and BoJ call rate", "(computed)",
            "Computed: monthly average EFFR minus monthly average BoJ overnight call rate.")
    if "us_effr" in series and "jp_call" in series:
        task("Derived spread", t_spread)
    return {"series": series, "status": status}


def main() -> int:
    global FIXTURES
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures", help="read saved responses from this folder instead of the internet")
    args = ap.parse_args()
    FIXTURES = args.fixtures

    os.makedirs(os.path.join(DATA, "series"), exist_ok=True)
    started = datetime.now(timezone.utc)
    prev_path = os.path.join(DATA, "dashboard.json")
    prev = json.load(open(prev_path, encoding="utf-8")) if os.path.exists(prev_path) else {}

    res = build()
    series, status = res["series"], res["status"]

    # Keep the previous good copy of any series that failed this run
    for sid, s in (prev.get("series") or {}).items():
        if sid not in series:
            s["stale"] = True
            series[sid] = s

    all_ok = all(v == "ok" for v in status.values())
    now_iso = started.replace(microsecond=0).isoformat()
    payload = {
        "title": "Japan Macro Dashboard",
        "refresh": {
            "last_attempt_utc": now_iso,
            "last_successful_refresh_utc": now_iso if all_ok else (prev.get("refresh") or {}).get("last_successful_refresh_utc"),
            "status": status,
            "all_ok": all_ok,
            "mode": "fixtures (offline test)" if FIXTURES else "live",
        },
        "series": series,
    }
    with open(prev_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    for sid, s in series.items():
        with open(os.path.join(DATA, "series", f"{sid}.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["period", "value", "unit", "source"])
            for p, v in s["data"]:
                w.writerow([p, v, s["unit"], s["source"]])

    log = os.path.join(DATA, "refresh_log.csv")
    new = not os.path.exists(log)
    with open(log, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["run_utc", "mode", "series_id", "status", "latest_period", "latest_value", "n_obs"])
        for sid, s in series.items():
            st = "stale (kept previous)" if s.get("stale") else "ok"
            w.writerow([now_iso, payload["refresh"]["mode"], sid, st, s["latest_period"], s["latest_value"], s["n_obs"]])

    with open(TEMPLATE, encoding="utf-8") as f:
        html = f.read().replace("/*__DATA__*/null", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    with open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Refresh {'OK' if all_ok else 'PARTIAL'} at {now_iso}")
    for k, v in status.items():
        print(f"  {k:<18} {v}")
    for sid, s in series.items():
        print(f"  {sid:<13} latest {s['latest_period']:<11} = {s['latest_value']:<10} ({s['n_obs']} obs)")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
