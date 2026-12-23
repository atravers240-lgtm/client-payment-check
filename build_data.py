"""Collect payment estimates for every company the web page covers.

    python build_data.py docs/companies.json

Takes several minutes: it asks the SEC about each company in turn, staying
under its limit of 10 requests a second. If it stops, run it again and it
carries on from where it left off.
"""
import gzip
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import payment_check as pc

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SECONDS_BETWEEN_REQUESTS = 1 / 7
YEARS_KEPT = 8

lock = threading.Lock()
next_slot = 0.0


def get(url):
    """Download JSON without going over the request limit; None if it doesn't exist."""
    global next_slot
    for attempt in range(4):
        with lock:
            wait = max(0.0, next_slot - time.monotonic())
            next_slot = max(next_slot, time.monotonic()) + SECONDS_BETWEEN_REQUESTS
        time.sleep(wait)
        request = urllib.request.Request(
            url, headers={"User-Agent": "client-payment-check/0.1", "Accept-Encoding": "gzip"}
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return json.loads(body)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if error.code == 403:  # refused: stop, don't hammer the site
                raise
            problem = error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            problem = error
        time.sleep(2 ** attempt)
    raise problem


def summarise(cik):
    """One company's record, or None if it has no recent usable figures."""
    facts = get(pc.FACTS_URL.format(cik=cik))
    rows = pc.days_to_pay(facts or {})
    if not rows or (date.today() - date.fromisoformat(rows[-1]["year_end"])).days > pc.STALE_DAYS:
        return None
    about = get(SUBMISSIONS_URL.format(cik=cik)) or {}
    return {
        "cik": cik,
        "name": about.get("name") or facts["entityName"],
        "tickers": about.get("tickers") or [],
        "industry": about.get("sicDescription") or "",
        "accn": rows[-1]["accn"],
        "years": [[r["year_end"], round(r["days"], 1), r["owed"], r["cost"]] for r in rows[-YEARS_KEPT:]],
    }


def write_page_data(records, collected, output):
    """Save one company per line, with the short field names that docs/index.html reads."""
    lines = []
    for r in records:
        latest = r["years"][-1]
        lines.append(json.dumps({
            "c": r["cik"],
            "n": re.sub(r"\s*[/\\]([A-Z ]+[/\\]?)?$", "", r["name"]),  # drop filing notes such as "/DE/"
            "t": r["tickers"],
            "i": r["industry"],
            "a": r["accn"],
            "o": latest[2],  # owed to suppliers
            "k": latest[3],  # yearly cost
            "y": [year[:2] for year in r["years"]],
            "d": collected,
        }, separators=(",", ":"), ensure_ascii=False))
    Path(output).write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8")


def main(output):
    progress = Path(str(output) + ".progress")
    done = {}
    if progress.exists():
        for line in progress.read_text().splitlines():
            cik, record = json.loads(line)
            done[cik] = record
    last_year = date.today().year - 1
    with_costs = {
        row["cik"]
        for year in (last_year, last_year - 1)
        for tag in pc.COST_TAGS
        for row in pc.fetch_everyone(tag, f"CY{year}")
    }
    wanted = [cik for cik in pc.list_companies(last_year) if cik in with_costs]
    todo = [cik for cik in wanted if cik not in done]
    print(f"{len(wanted)} companies, {len(todo)} still to fetch", flush=True)
    with ThreadPoolExecutor(12) as pool, progress.open("a") as log:
        for count, (cik, record) in enumerate(zip(todo, pool.map(summarise, todo)), 1):
            done[cik] = record
            log.write(json.dumps([cik, record]) + "\n")
            if count % 200 == 0:
                log.flush()
                print(count, flush=True)
    records = sorted((done[c] for c in wanted if done[c]), key=lambda r: r["name"].lower())
    write_page_data(records, date.today().isoformat(), output)
    progress.unlink()
    print(f"Saved {len(records)} companies to {output}")


if __name__ == "__main__":
    main(sys.argv[1])
