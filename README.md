# Persona Intelligence application assessment

This project contains a manual, bounded assessment workflow for the Persona
Intelligence application, repeatable API/current-view comparisons, and a
separate FSA chart-capture mode. The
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

The all-pages and API-regression workflows write `assessment.json` and
`assessment.md`. FSA
chart-capture mode also writes `chart-data.csv` and `chart-data.json`. New run
outputs are ignored by Git. Raw network response bodies, browser cookies,
authorization headers, and URL queries are not intentionally saved. FSA
chart data and other metadata may still be sensitive. Do not put credentials
in URLs or command lines. Review all files and obtain approval before sharing.

## Repeatable API-versus-UI regression

The original all-pages command captures metadata only. The historical matrix
and over-fetch findings were discovered in a separate browser-assisted review,
not by assertions in that command. The new, separate mode makes the seven
discussed series-endpoint checks repeatable:

```powershell
.\.venv\Scripts\python.exe assessment.py --api-regression --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\api-run-001
```

Sign in, then follow each terminal instruction in the opened browser. The
operator selects the controls and confirms the view; this is not an unattended
end-to-end suite. Each case is armed before the prompt. After selecting the
requested state, change the relevant control away and back to force a fresh
request, wait for the chart to settle, and press Enter. Cached responses from
before the case are not reused. Keep navigation within the single opened
application tab and use its normal hash-route links, not a full reload.

The bundled contracts in [api_cases.json](api_cases.json) cover:

| API | Comparison |
|---|---|
| `pv_matrix` | 13 regional bubbles; HH2025, FW2025 and FW2035 required; additional HH2035 flagged |
| `cm_matrix` | 42 CMA bubbles; the same three stock inputs; additional HH2035 flagged |
| `pv_trajectory` | Five specified regions, Financial Wealth, 2005-2035: 155 required stock inputs |
| `pv_rank` | 13 regions, 2025; a Canada record is beyond the declared regional contract |
| `cm_rank` | All provinces, Top 5, 2024; more than five entities or Canada is flagged |
| `gx_share` | Canada, five generations excluding Gen Alpha, wealth, 2006-2035: 150 inputs |
| `gx_trend` | Independent chart controls with the same five-generation contract |

### What is checked and retained

- The expected route, visible ECharts series/point counts, and configured axis
  terms must match. **The operator must verify the selected filters and legend
  identities**: matching chart counts alone cannot prove those are correct.
- A temporary, same-origin observer follows only the approved case endpoints
  through the application's normal `fetch` consumption. It supports plaintext
  JSON and response buffers linked to the application's normal WebCrypto
  decryption. It does not obtain keys, change requests, or send extra probes.
- The observer retains only year labels and `(entity, measure, year)`
  coordinates, for example `("ON", "hh", 2035)`, plus status/error metadata.
  Financial stock values and plaintext bodies are not sent to Python or saved.
- All supported `hh` and `fw` entries are checked, including nested generation
  identifiers. A present numeric zero counts as data; a null placeholder does
  not. Null-only records still count as returned entities and cannot hide
  additional geographies. Array positions must align with the response's `years`. Sparse,
  year-keyed measure objects are also supported.
- Reports identify additional coordinates, missing required inputs, additional
  entity counts, and incomplete observations. A historical 52-stock provincial
  matrix produces 13 additional `hh/2035` coordinates; the 168-stock CMA shape
  produces 42. A minimized matrix needs 39/126 numeric stock inputs respectively.
- HTTP 200 without a decoded supported shape is **unverified**, not matched.
  Missing traffic, observation limits, unknown formats, pending/failed requests,
  or a mismatched chart are also unverified. Changed response years and missing
  or additional supported coordinates are contract mismatches.
- Hooks are restored on completion or interruption, and the isolated browser
  is closed. A first-party API 403/429 aborts the walkthrough without a completed
  report. The observer does not intercept every transport: XHR, workers,
  response clones and other unsupported decode paths may remain unverified.

Exit codes: **0** means all sampled contracts matched; **1** means at least one
contract mismatch and no unverified case; **2** means incomplete/unverified
coverage or an execution error. Neither exit 0 nor HTTP 200 certifies the entire
API suite, authorization, numerical correctness, backend completeness, or rate
limits. The older `--all-pages` command remains a separate eight-page inventory.

### Adjusting the expected input contract

Use `--api-cases .\my-api-cases.json` with an approved local JSON case list to
add selections or update expectations. The supported response family is
`{years: [...], geos: {...hh/fw...}}`; this is not a universal API-schema
validator. Each case declares its route, endpoint, manual instructions, chart
ID/counts, years, and required measure/year inputs. Specify exact `entities`
where possible. `entity_count` plus `forbidden_entities` only checks cardinality
and explicit exclusions; it cannot detect equally sized substitutions or prove
the numerical correctness of a Top 5 ranking.

Account for verified tooltip, status, export, and calculation dependencies,
not just plotted points. For an exact-entity case, optional `allowed_inputs`
can document legitimate ancillary inputs without requiring their delivery:

```json
"allowed_inputs": [
  {
    "entity": "CA",
    "measure": "hh",
    "years": [2025],
    "reason": "Verified national household status calculation"
  }
]
```

This example is not enabled by default. Verify the current consumer before
adding it. The bundled wealth-trajectory case is a wealth-only contract;
historical versions also used household stocks for a status calculation.
Similarly, the matrix contract flags HH2035 beyond the three declared displayed
inputs; it does not prove that no current adapter, tooltip or export reads it.
Do not treat every non-plotted value as unnecessary or unauthorized.

The bundled checks are regression samples, not all combinations across all
19 historically observed financial-data routes. New API families require
explicit shape adapters and corresponding consumer expectations; unsupported
families must not be marked matched just because they returned 200.

Tests use synthetic fixtures, including an actual headless Chromium
fetch/WebCrypto flow, minimized responses, historical surplus shapes, stale
evidence, and cleanup. They do not authenticate to the development app.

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
above is a separate, metadata-only inventory; use API regression for the
supported repeatable comparisons described above. Detailed evidence remains outside this
repository and should be shared only with appropriate approval.

Historical assessment reports and scan evidence are not part of this source
handoff. Review those artifacts separately and obtain approval before sharing
them; generated chart data may contain sensitive information.
