# Persona Intelligence application assessment

This project contains a manual, bounded assessment workflow for the Persona
Intelligence application, plus a separate FSA chart-capture mode. The
all-pages workflow covers Overview, Province and Territories, CMA, FSA,
Generational, Gender, Summary Report, and Chart Builder.

The all-pages workflow requires a person to navigate each page in an approved
test environment. It records route, visible headings and control labels,
table headers and row counts, chart-region counts, and limited first-party
API response metadata. It does not crawl or navigate pages automatically, and
does not save chart/table values or API response bodies. It is not a security
certification and does not establish backend completeness, authorization,
tenant isolation, or that the application is secure.

## Setup and run

Use an authorized HTTPS development environment with synthetic data and an
approved test account. On Windows, from this folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe assessment.py --all-pages --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\run-001
```

Sign in with the approved test account. Then manually visit each documented
route, wait for the page to finish loading, and press Enter in the terminal
when prompted:

1. `#/dashboard/overview`
2. `#/dashboard/province`
3. `#/dashboard/cma`
4. `#/dashboard/fsa`
5. `#/dashboard/generation`
6. `#/dashboard/gender`
7. `#/report`
8. `#/builder`

The workflow stops if the current page is not the expected route or if it
observes a first-party API 403 or 429, and does not write a report for an
incomplete walkthrough. Since you navigate manually, it cannot prevent
requests made by the application during browsing. It does not click through
pages for you. Use a new output directory for each run; existing directories
are never overwritten. This mode does not support anonymous probes.

The default mode remains the narrower FSA chart capture. In the opened
browser, sign in and open the FSA opportunity matrix. Set Age, Income and
Wealth to All and the growth window to 2025-2035 projected, then press Enter.
It saves chart data and can optionally make explicitly selected same-origin
anonymous probes. Use only approved endpoints and synthetic data.

`--browser-executable` selects an installed Chromium browser. A failed write
may leave a partial directory; inspect it and choose a new path. Run unit tests with
`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`.

In FSA chart-capture mode, optional probes require explicitly approved
same-origin `/api/` endpoints: `--anonymous-url 'https://<host>/api/<path>'`
sends one GET; `--anonymous-graphql-url 'https://<host>/api/<path>'` sends
one fixed, read-only introspection POST. Neither follows redirects. A 403 or
429 from the GET skips the POST. Statuses alone do not prove authorization or
throttling.

## Results and sharing

The all-pages workflow writes `assessment.json` and `assessment.md`. FSA
chart-capture mode also writes `chart-data.csv` and `chart-data.json`. New run
outputs are ignored by Git. Raw network response bodies, browser cookies,
authorization headers, and URL queries are not intentionally saved. FSA
chart data and other metadata may still be sensitive. Do not put credentials
in URLs or command lines. Review all files and obtain approval before sharing.

## Historical all-pages review

A separate authenticated review looked beyond the rendered UI: it inspected
sampled API responses across the application and compared their records,
measures, and series with what each active page or visualization displayed.
This revealed cases where a response supplied additional data beyond the
current UI view, helping identify concrete opportunities to minimize API
responses. The finding is about what the sampled API responses delivered to
the signed-in application, not access beyond the account's authorization.

The review covered representative pages and API contexts, not every backend
route or possible filter combination. It did not establish unauthorized
access, backend completeness, or tenant isolation. The all-pages command
above is a separate, metadata-only inventory; it does not reproduce the
historical response-body comparison. Detailed evidence remains outside this
repository and should be shared only with appropriate approval.

Historical assessment reports and scan evidence are not part of this source
handoff. Review those artifacts separately and obtain approval before sharing
them; generated chart data may contain sensitive information.
