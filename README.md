# Client payment check

Look up roughly how long a US public company takes to pay its suppliers, before
you agree to work for it.

**[Open the live page](https://atravers240-lgtm.github.io/client-payment-check/)**

![The look-up page showing Nike at about 50 days](screenshot.png)

## Why

Late payment is a common problem for small businesses. In
[QuickBooks' 2026 report](https://quickbooks.intuit.com/r/small-business-data/small-business-late-payments-report-2026/),
59% of the US owners surveyed had invoices at least 30 days overdue. Many tools
chase an invoice once it is late. This one helps earlier, when you are deciding
whether to take the job.

## What it does

- Estimates days to pay for 2,064 public companies, from their official yearly
  reports to the SEC (the US regulator for public companies).
- Shows how the estimate has changed over the years.
- Compares a company with the rest and with the largest firms in its industry.
- Links to the official report behind each estimate.

## How it works

    days to pay = money owed to suppliers / yearly cost of goods x days in the year

1. `build_data.py` asks the SEC's public data service about 2,700 companies,
   staying under its request limit and picking up where it left off if it stops.
2. `payment_check.py` picks out the yearly figures. Companies label the same
   number in different ways, and later reports correct earlier ones, so it
   handles both.
3. `docs/index.html` is the look-up page. It is plain HTML, CSS and JavaScript,
   with no framework.

## Run it

You need Python 3.9 or newer. There is nothing else to install.

Look up companies from the command line:

    python payment_check.py Pfizer
    python payment_check.py Walmart "Home Depot" Costco --csv results.csv

`sample_results.csv` shows what the saved file looks like.

Open the page on your own computer, then go to http://localhost:8000:

    python -m http.server --directory docs

Refresh the page's figures, which takes about 15 minutes:

    python build_data.py docs/companies.json

Run the tests:

    python -m unittest

If the SEC refuses requests from `payment_check.py`, set `SEC_CONTACT` to an
email address you are happy to share with it.

## What it can't tell you

- It does not show whether a company pays **late**, only roughly how long it takes.
- It is one average across all suppliers. Small suppliers may be treated differently.
- Money owed for large one-off purchases, such as buildings, pushes the number up.
- It suits companies that sell goods. It works poorly for most service companies.
- When the formula gives more than a year, the page shows no estimate.
- Private companies are not covered, nor are public ones that don't report these
  figures separately, such as banks.
- The page's figures were collected on December 23, 2026.
