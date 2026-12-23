"""Client payment check: roughly how long does a US public company take to pay suppliers?

    python payment_check.py Pfizer
    python payment_check.py Walmart "Home Depot" Costco --csv results.csv

It reads the yearly reports companies file with the SEC (the US regulator for
public companies) and estimates:

    days to pay = money owed to suppliers / yearly cost of goods x days in the year

This is an average across all suppliers. A high number does NOT prove that a
company pays late: it may have agreed long payment terms, or owe money for large
one-off purchases such as buildings, which pushes the estimate up.

The SEC asks automated visitors to say who they are. Set SEC_CONTACT to an
email address you are happy to share with the SEC if it refuses requests.
"""
import argparse
import csv
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FRAME_URL = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json"
FILING_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accn}-index.htm"

# Companies label the same number differently. Earlier labels are preferred.
OWED_TAGS = ["AccountsPayableCurrent", "AccountsPayableTradeCurrent"]
COST_TAGS = ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"]
ANNUAL_FORMS = {"10-K", "10-K/A"}

CACHE_DIR = Path.home() / ".cache" / "client-payment-check"
CACHE_SECONDS = 24 * 60 * 60
STALE_DAYS = 550  # a yearly report older than about 18 months is out of date
MIN_COMPARISON = 1000
MAX_TYPICAL_DAYS = 365  # above this the formula usually doesn't suit the company

SUFFIXES = {"inc", "corp", "corporation", "co", "company", "ltd", "plc", "llc", "the", "de", "new"}


def fetch(url):
    """Download JSON, keeping a copy for a day so the SEC isn't asked twice."""
    saved = CACHE_DIR / (re.sub(r"\W+", "_", url) + ".json")
    if saved.exists() and time.time() - saved.stat().st_mtime < CACHE_SECONDS:
        return json.loads(saved.read_text())
    contact = os.environ.get("SEC_CONTACT", "")
    request = urllib.request.Request(
        url, headers={"User-Agent": f"client-payment-check/0.1 {contact}".strip()}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        text = response.read().decode("utf-8")
    data = json.loads(text)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    saved.write_text(text)
    time.sleep(0.2)  # stay well under the SEC's request limit
    return data


def simplify(name):
    """'The Coca-Cola Co' -> 'coca cola', so names can be compared."""
    words = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("'", "")).split()
    return " ".join(w for w in words if w not in SUFFIXES)


def list_companies(year):
    """{SEC company number: name} for companies that reported supplier debts recently."""
    names = {}
    for y in (year, year - 1):  # two years, because the newest one fills up slowly
        for tag in OWED_TAGS:
            for row in fetch_everyone(tag, f"CY{y}Q4I"):
                names.setdefault(row["cik"], row["entityName"])
    return names


def find_company(query, companies):
    """Return (number, name) pairs matching a name; one pair means a clear match."""
    wanted = simplify(query)
    if not wanted:
        return []
    exact = [(cik, name) for cik, name in companies.items() if simplify(name) == wanted]
    if exact:
        return exact
    pattern = re.compile(rf"\b{re.escape(wanted)}\b")
    return [(cik, name) for cik, name in companies.items() if pattern.search(simplify(name))]


def yearly_values(facts, tag, is_total_for_year):
    """{year-end date: fact} from yearly reports. Later corrections win."""
    found = {}
    entries = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])
    for entry in entries:
        if entry.get("form") not in ANNUAL_FORMS:
            continue
        if is_total_for_year:
            if "start" not in entry:  # a few reports are mislabelled; skip those figures
                continue
            days = (date.fromisoformat(entry["end"]) - date.fromisoformat(entry["start"])).days + 1
            if not 350 <= days <= 380:  # skip quarters; allow 52- and 53-week years
                continue
            entry = {**entry, "days": days}
        previous = found.get(entry["end"])
        if previous is None or entry["filed"] >= previous["filed"]:
            found[entry["end"]] = entry
    return found


def days_to_pay(facts):
    """Yearly estimates, oldest first, using one pair of labels so years compare fairly."""
    best = []
    for owed_tag in OWED_TAGS:
        owed = yearly_values(facts, owed_tag, False)
        for cost_tag in COST_TAGS:
            cost = yearly_values(facts, cost_tag, True)
            rows = [
                {
                    "year_end": end,
                    "days": owed[end]["val"] / cost[end]["val"] * cost[end]["days"],
                    "owed": owed[end]["val"],
                    "cost": cost[end]["val"],
                    "accn": cost[end]["accn"],
                    "labels": f"{owed_tag} / {cost_tag}",
                }
                for end in sorted(owed.keys() & cost.keys())
                if cost[end]["val"] > 0 and owed[end]["val"] >= 0
            ]
            if rows and (not best or rows[-1]["year_end"] > best[-1]["year_end"]):
                best = rows
    return best


def fetch_everyone(tag, period):
    """One figure for every company that reported it; empty if nobody used this label."""
    try:
        return fetch(FRAME_URL.format(tag=tag, period=period))["data"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []
        raise


def all_company_days(year):
    """Estimates for every company with figures for this calendar year."""
    def by_company(tags, period):
        merged = {}
        for tag in tags:
            for row in fetch_everyone(tag, period):
                merged.setdefault(row["cik"], row["val"])
        return merged

    owed = by_company(OWED_TAGS, f"CY{year}Q4I")
    cost = by_company(COST_TAGS, f"CY{year}")
    days = [owed[c] / cost[c] * 365 for c in owed.keys() & cost.keys() if cost[c] > 0 and owed[c] >= 0]
    return [d for d in days if d <= MAX_TYPICAL_DAYS]


def describe(name, rows, everyone, today=None):
    """Plain-language summary. Never says a company 'pays late': the data can't show that."""
    latest = rows[-1]
    lines = [f"{name}: about {latest['days']:.0f} days to pay suppliers (year ending {latest['year_end']})"]
    end = date.fromisoformat(latest["year_end"])
    if ((today or date.today()) - end).days > STALE_DAYS:
        lines.append("  Warning: this is the newest usable report, and it is out of date.")
    if latest["days"] > MAX_TYPICAL_DAYS:
        lines.append("  Warning: over a year. The formula probably doesn't suit this kind of company.")
    earlier = [r for r in rows if 1050 <= (end - date.fromisoformat(r["year_end"])).days <= 1140]
    if earlier:
        change = round(latest["days"]) - round(earlier[-1]["days"])
        if abs(change) < 5:
            lines.append(f"  Trend: about the same as three years earlier ({earlier[-1]['days']:.0f} days).")
        else:
            word = "longer" if change > 0 else "shorter"
            lines.append(f"  Trend: {abs(change)} days {word} than three years earlier ({earlier[-1]['days']:.0f} days).")
    if everyone and latest["days"] <= MAX_TYPICAL_DAYS:
        slower_than = sum(d < latest["days"] for d in everyone) / len(everyone)
        lines.append(
            f"  Compared with {len(everyone):,} public companies: longer than {slower_than:.0%} of them "
            f"(middle value: {statistics.median(everyone):.0f} days)."
        )
    return lines


def check(query, companies):
    """Return (number, name, rows), or raise LookupError with a helpful message."""
    matches = find_company(query, companies)
    if not matches:
        raise LookupError(
            f"{query}: not found. It may be private, foreign, listed under another name, "
            "or a company such as a bank that doesn't report the figures needed."
        )
    if len(matches) > 1:
        choices = "; ".join(name for _, name in matches[:8])
        raise LookupError(f"{query}: {len(matches)} matches. Try again with a full name, such as: {choices}")
    cik, name = matches[0]
    rows = days_to_pay(fetch(FACTS_URL.format(cik=cik)))
    if not rows:
        raise LookupError(f"{name}: its yearly reports don't list the figures needed.")
    return cik, name, rows


def main():
    parser = argparse.ArgumentParser(description="Estimate how long US public companies take to pay suppliers.")
    parser.add_argument("company", nargs="+", help="company names, in quotes if longer than one word")
    parser.add_argument("--csv", help="also save every year's figures to this file")
    args = parser.parse_args()

    table, failed = [], False
    try:
        last_year = date.today().year - 1
        companies = list_companies(last_year)
        everyone = all_company_days(last_year)
        if len(everyone) < MIN_COMPARISON:  # early in the year, few reports are in yet
            everyone = all_company_days(last_year - 1)
        for query in args.company:
            try:
                cik, name, rows = check(query, companies)
            except LookupError as problem:
                print(problem, "\n")
                failed = True
                continue
            print("\n".join(describe(name, rows, everyone)))
            for row in rows:
                row["company"] = name
                row["filing"] = FILING_URL.format(
                    cik=cik, folder=row["accn"].replace("-", ""), accn=row["accn"]
                )
            print(f"  Source: {rows[-1]['filing']}\n")
            table += rows
    except urllib.error.HTTPError as error:
        hint = " Set SEC_CONTACT to an email address and try again." if error.code == 403 else ""
        sys.exit(f"The SEC refused the request ({error.code}).{hint}")
    except urllib.error.URLError as error:
        sys.exit(f"Could not reach the SEC: {error.reason}")

    if table:
        print("These are estimates across all suppliers. A high number does not prove a company pays late.")
    if args.csv and table:
        with open(args.csv, "w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(["company", "year_end", "days_to_pay", "owed_to_suppliers", "cost_of_goods", "labels_used", "filing"])
            for r in table:
                writer.writerow([r["company"], r["year_end"], round(r["days"], 1), r["owed"], r["cost"], r["labels"], r["filing"]])
        print(f"Saved {len(table)} rows to {args.csv}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
