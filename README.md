# Persona Intelligence FSA extraction assessment

A bounded, app-specific Python tool that collects the points already visible
in the signed-in FSA opportunity matrix. It records selected filters and
metadata for up to 200 observed first-party API responses, and can optionally
make one anonymous GET and one anonymous GraphQL introspection POST.

It does **not** test comprehensive scraping resistance, slicing correctness,
pagination, rate limits, exports, role or tenant isolation, or monitoring.
It cannot establish that the app is secure or that the full dataset can be
reconstructed. Successful execution means collection completed, not that a
security control passed. This new script has unit tests but has not yet been
verified end-to-end against the live app.

## Setup and run

Use an authorized HTTPS development environment with synthetic data and an
approved test account. On Windows, from this folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe assessment.py --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\run-001
```

In the opened browser, sign in and open the FSA opportunity matrix. Set Age,
Income and Wealth to All and the growth window to 2025-2035 projected. Once
loaded, press Enter in the terminal. Use a new output directory for each run;
existing directories are never overwritten. `--browser-executable` selects
an installed Chromium browser. A failed write may leave a partial directory;
inspect it and choose a new path. Run unit tests with
`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`.

The tool stops collection if it observes a first-party API 403 or 429.
Events may be processed only after Enter; it cannot stop requests made while
you browse manually. Optional probes require explicitly approved same-origin
`/api/` endpoints: `--anonymous-url 'https://<host>/api/<path>'` sends one
GET; `--anonymous-graphql-url 'https://<host>/api/<path>'` sends one fixed,
read-only introspection POST. Neither follows redirects. A 403 or 429 from the
GET skips the POST. Statuses alone do not prove authorization or throttling.

## Results and sharing

Each completed run writes `chart-data.csv`, `chart-data.json`,
`assessment.json`, and `assessment.md` to its output directory. New run
outputs are ignored by Git. Raw network response bodies, browser cookies,
authorization headers and URL queries are not intentionally saved; chart
data, response paths and other metadata can still contain sensitive
information. Do not put credentials in URLs or command lines. Review all
files and obtain approval before sharing.

Historical assessment reports and scan evidence are not part of this source
handoff. Review those artifacts separately and obtain approval before sharing
them; generated chart data may contain sensitive information.
