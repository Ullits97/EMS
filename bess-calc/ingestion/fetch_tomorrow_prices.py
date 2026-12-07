"""Fetch tomorrow's day-ahead spot prices from Energi Data Service and build
(or send) a request for the opt-in schedule export endpoint.

Usage (stdlib only, no extra deps):
    python ingestion/fetch_tomorrow_prices.py --area DK1 --soc 35 \\
        --capacity 10 --power 5 --load 0.6 [--date 2026-12-08] \\
        [--api http://localhost:8000 --tenant demo [--format ha]]

Without --api the request body is printed (or written with --out). With
--api it is POSTed to /api/v1/tenants/<tenant>/schedule and the response is
printed. Day-ahead prices are published ~13:00 CET for the next day; if the
fetch fails or returns too few values, the price field is omitted and the
API falls back to its built-in sample curve (``price_source: "sample"``).

Tries the ``DayAheadPrices`` dataset (15-min, from Oct 2025) first, then the
legacy hourly ``Elspotprices`` dataset.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

EDS = "https://api.energidataservice.dk/dataset"
DATASETS = (
    ("DayAheadPrices", "TimeDK", "DayAheadPriceDKK"),
    ("Elspotprices", "HourDK", "SpotPriceDKK"),
)


def fetch_prices(day: dt.date, area: str, timeout: float = 30.0) -> list[float] | None:
    """Spot prices for one local day in DKK/kWh, or None if unavailable."""
    start = day.isoformat()
    end = (day + dt.timedelta(days=1)).isoformat()
    for dataset, time_col, price_col in DATASETS:
        params = {
            "start": f"{start}T00:00",
            "end": f"{end}T00:00",
            "filter": json.dumps({"PriceArea": [area]}),
            "columns": f"{time_col},{price_col}",
            "sort": f"{time_col} asc",
            "limit": 0,
        }
        url = f"{EDS}/{dataset}?{urllib.parse.urlencode(params)}"
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                records = json.load(resp).get("records", [])
        except (
            OSError,
            ValueError,
        ) as exc:  # network/proxy/HTTP/JSON -> next / fallback
            print(f"[warn] {dataset}: {exc}", file=sys.stderr)
            continue
        prices = [r[price_col] for r in records if r.get(price_col) is not None]
        # 23-25 hourly or 92-100 quarter-hourly values for a full day.
        if 23 <= len(prices) <= 25 or 92 <= len(prices) <= 100:
            return [round(p / 1000.0, 5) for p in prices]  # DKK/MWh -> DKK/kWh
        print(f"[warn] {dataset}: {len(prices)} values for {start}", file=sys.stderr)
    return None


def build_body(args: argparse.Namespace, prices: list[float] | None) -> dict:
    body: dict = {
        "date": args.date.isoformat(),
        "battery": {"capacity_kwh": args.capacity, "power_kw": args.power},
        "soc_pct": args.soc,
        "load_kwh": args.load,
        "pv_kwh": args.pv,
        "site": {"price_area": args.area, "dso": args.dso},
    }
    if prices is not None:
        body["spot_prices_dkk_kwh"] = prices
    return body


def main(argv: list[str] | None = None) -> int:
    tomorrow = dt.datetime.now().astimezone().date() + dt.timedelta(days=1)
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument("--date", type=dt.date.fromisoformat, default=tomorrow)
    p.add_argument("--area", choices=("DK1", "DK2"), default="DK1")
    p.add_argument("--dso", choices=("n1", "radius", "cerius"), default="n1")
    p.add_argument("--soc", type=float, required=True, help="current SoC in %%")
    p.add_argument("--capacity", type=float, default=10.0, help="kWh")
    p.add_argument("--power", type=float, default=5.0, help="kW")
    p.add_argument("--load", type=float, default=0.5, help="expected kWh per hour")
    p.add_argument("--pv", type=float, default=0.0, help="expected PV kWh per hour")
    p.add_argument(
        "--offline", action="store_true", help="skip fetching; use sample prices"
    )
    p.add_argument(
        "--api", help="base URL of the calculator API, e.g. http://localhost:8000"
    )
    p.add_argument("--tenant", default="demo")
    p.add_argument("--format", choices=("json", "ha"), default="json")
    p.add_argument(
        "--out", help="write the request body (or API response) to this file"
    )
    args = p.parse_args(argv)

    prices = None if args.offline else fetch_prices(args.date, args.area)
    if prices is None:
        print("[info] using the API's built-in sample prices", file=sys.stderr)
    body = build_body(args, prices)

    if args.api:
        url = f"{args.api.rstrip('/')}/api/v1/tenants/{args.tenant}/schedule?format={args.format}"
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                output = json.load(resp)
        except urllib.error.HTTPError as exc:
            hint = (
                " (is `schedule_export: true` set for this tenant?)"
                if exc.code == 404
                else ""
            )
            print(
                f"[error] {url}: HTTP {exc.code}{hint}: {exc.read().decode()}",
                file=sys.stderr,
            )
            return 1
    else:
        output = body

    text = json.dumps(output, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
