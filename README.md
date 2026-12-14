# Persona Intelligence: developer and QA assessment runbook

This framework helps answer:

> For the UI state we selected, did the API return only the declared inputs
> that the chart and its verified supporting features need?

It compares **what the API delivered** with an explicit **expected-input
contract**. For example, it can flag a 2035 household count returned for a
matrix whose displayed measures need only the 2025 household count.

**This is a guided workflow, not an unattended application test suite.**
A tester signs in, selects the requested UI state, and confirms when it is
ready. The framework observes responses and performs the supported comparisons.
It does not automatically discover every API, validate every financial number,
or certify access control.

## 1. Choose the right workflow

| Your goal | Mode | What it produces |
|---|---|---|
| Reproduce the seven documented API/current-view comparisons | `--api-regression` | Additional/missing input coordinates, entity counts, chart checks, and unresolved cases |
| Inventory all eight application areas | `--all-pages` | Page structure and first-party API response metadata; **no API-versus-UI assertions** |
| Export the displayed FSA matrix's chart values | Default, without either flag | Chart data plus an assessment summary |

These are separate modes. Start with **API regression** when investigating
over-fetching; an all-pages inventory or HTTP 200 result is not a substitute.

### Responsibilities

- **QA:** use the specified selections, verify visible filters and legend
  identities, trigger fresh traffic, and retain the generated report.
- **Developers:** verify all legitimate consumers, investigate mismatches,
  minimize responses where appropriate, and rerun the same cases.
- **Both:** review the expected-input contract before calling a returned field
  unnecessary. A tooltip, status, export, or calculation may need data that is
  not directly plotted.

## 2. Prerequisites and setup

Use an **authorized HTTPS test environment with synthetic data and an approved
test account**. The confirmation flags acknowledge those conditions; they do
not verify them or grant permission.

On Windows, open PowerShell:

```powershell
git clone https://github.com/mahakhu/IE-PythonDashboardExtractionFramework.git
Set-Location .\IE-PythonDashboardExtractionFramework
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

If you already have the repository, start from that checkout instead of
cloning again. Use the explicit virtual-environment Python commands below;
activation is not required.

Before a run:

- Confirm the deployment and expected dataset with the development team.
- Replace `https://<approved-host>/` with the approved application's URL.
- Keep credentials out of URLs, commands, case files, and reports.
- Choose a **new output directory** for every run. Existing directories are
  never overwritten.

## 3. QA: run API regression

From the repository folder:

```powershell
.\.venv\Scripts\python.exe assessment.py --api-regression --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\api-run-001
$LASTEXITCODE
```

### Browser and terminal steps

1. Sign in with the approved test account **in the browser opened by the
   command**. An existing shared browser session is not reused.
2. Return to the application, then press Enter at the sign-in prompt.
3. Read the next case's route and instructions in the terminal. Observation
   for that case has now been armed.
4. Navigate using the application's normal links in the **same tab**. Do not
   open another tab, press Refresh, or perform a full-page navigation mid-case.
5. Apply every requested selection. Check the visible controls and legend
   yourself: chart counts alone cannot prove the selected identities.
6. Change the relevant control **away and back** to its requested value.
   This triggers a fresh request after the case was armed.
7. Wait until loading finishes and the correct chart/status is displayed.
   Only then press Enter in the terminal.
8. Read the case result and repeat for the next prompt. Generational chart
   controls are independent; configure each chart separately.
9. After the walkthrough, read the output summary and detailed case results.

If the UI cannot produce the requested state, do not force disabled controls
or guess an equivalent selection. Record the difference and review the case
with the developer.

### The seven bundled cases

Full instructions and machine-readable expectations are in
[api_cases.json](api_cases.json). The table below summarizes the same cases.
Endpoint names below are under `/api/persona-series/`.

| Endpoint | Required UI state | Expected chart and API inputs |
|---|---|---|
| `pv_matrix` | Province and Territories; Age/Income/Wealth All; projected 2025-2035 matrix | 13 regional bubbles; per region: HH2025, FW2025, FW2035 |
| `cm_matrix` | CMA; demographics All; All provinces; projected 2025-2035 matrix | 42 CMA bubbles; the same three inputs per CMA; no Canada entity |
| `pv_trajectory` | Age 25-34; Income/Wealth All; Financial Wealth; 2005-2035; only Nova Scotia, Quebec, Ontario, Alberta, British Columbia | Five series, 155 points; wealth for those five regions and 31 years |
| `pv_rank` | Age 25-34; Income/Wealth All; Total Financial Wealth; 2025 | 13 regional bars; both household and wealth inputs for 2025 are required by the bundled contract; no Canada entity |
| `cm_rank` | Demographics All; All provinces; Top 5; Total Financial Wealth; 2024 | Five bars; both household and wealth inputs for 2024; no Canada entity |
| `gx_share` | Canada; 2006-2035; Total Financial Wealth; Absolute view; all generations except Gen Alpha | Five series, 150 points; wealth inputs for those five generations |
| `gx_trend` | Independently select Canada; 2006-2035; Total Financial Wealth; all generations except Gen Alpha | Five series, 150 points; the same generation/year selection |

`HH` means aggregate household count; `FW` means aggregate financial wealth.
These are not individual household records. The generation cases use the
deployed identifier mapping `0 = Gen Alpha`, with `1` through `5` selected.
Revalidate that mapping if the backend schema changes.

**Contract caveats:** the wealth-trajectory case is wealth-only. Historical
versions used some household stocks for a status calculation. The matrix cases
declare the three displayed inputs above; they do not prove that no current
adapter, tooltip, status, or export reads HH2035. Verify those consumers before
classifying an additional input as unused across the application.

## 4. How the comparison works

```text
Tester selects the declared UI state
    -> application makes its normal API request
    -> temporary observer summarizes the consumed response
    -> framework checks the route and visible chart shape
    -> received coordinates are compared with the case contract
    -> report records matched, mismatch, or unverified
```

The observer follows only the approved case endpoints on the exact application
origin. It supports plaintext JSON consumption and response buffers linked to
the application's **normal WebCrypto decryption**. It does not retrieve keys,
alter API requests, or send extra API probes in this mode.

The response's financial numbers are inspected transiently in the browser to
identify their presence. Only structural information is sent to Python:

```text
("ON", "hh", 2035)
```

That means "Ontario's household input for 2035 was present", not its value.
The framework intentionally does **not** export the extra financial values.

Supported series responses use the `years`/`geos` family with `hh` and `fw`
measures, including nested generation identifiers:

- Numeric zero counts as a delivered stock input.
- A null placeholder does not count as a stock input.
- Null-only records still count as returned entities.
- Measure arrays must align with the response's `years` array. Sparse,
  year-keyed measure objects are also supported.
- Fresh request-start order is used so an older response completing late does
  not replace a newer request.
- Missing, unsupported, or incomplete observations are not treated as passes.

### Worked example: why HH2035 is flagged

The projected matrix displays:

| Displayed measure | Inputs required |
|---|---|
| Average wealth per household in 2025 | `FW2025 / HH2025` |
| Financial-wealth CAGR, 2025-2035 | `(FW2035 / FW2025)^(1/10) - 1` |
| Bubble size: 2025 total wealth | `FW2025` |

Those measures need **three stock inputs per geography**, not four:

| Matrix | Four-input response: HH/FW for both years | Declared required inputs | Additional HH2035 coordinates |
|---|---:|---:|---:|
| Province and Territories | 13 x 4 = 52 | 13 x 3 = 39 | 13 |
| CMA | 42 x 4 = 168 | 42 x 3 = 126 | 42 |

For the first shape, the report identifies 13 additional `hh/2035` coordinates.
For the second, it identifies 42. These are counts of aggregate stock inputs,
not extra geographies or proof of unauthorized access.

When minimizing this response, preserve unambiguous year alignment. For
example, a null second household slot or a year-keyed household object can
omit the future stock while retaining both wealth years. Simply shortening
the household array without defining which year it represents is unverified.

## 5. Read the results

Each completed API-regression walkthrough writes:

| Generated file | Use |
|---|---|
| `assessment.md` | Human-readable case results and additional-coordinate breakdowns |
| `assessment.json` | Contracts used, detailed results, coordinate lists, counts, and limitations |

In the JSON report, inspect `cases[].result`:

- `issues`: why a case did not match or could not be verified.
- `surplus_coordinates`: supported stock inputs beyond the declared contract.
- `missing_coordinates`: required inputs absent from the observed response.
- `received_entities` and `additional_entity_count`: entity cardinality checks.
- `allowed_ancillary_slots_received`: documented optional supporting inputs
  that were received.
- `identity_check`: exact API identifiers, or count/exclusion checks only.

Some fields are absent when a case is unverified because comparison could not
proceed. For count-only cases such as CMA Top 5, extra records can be flagged
without identifying exactly which records should form the correct Top 5.
Do not use the stock-coordinate list alone to judge entity over-fetching.

### Case status and process exit code

| Case status | Meaning | Next action |
|---|---|---|
| `matched` | Fresh supported response and visible chart satisfy the sampled contract | Record the tested state; do not generalize to other selections |
| `mismatch` | Supported response differs from the declared inputs, years, or entity expectations | Confirm the UI state and consumer requirements, then investigate |
| `unverified` | Evidence is missing, unsupported, incomplete, or does not match the declared chart | Resolve the observation/setup problem and rerun |

| Exit code | Overall meaning |
|---|---|
| `0` | All sampled contracts matched; summary is `matched_sample_contracts` |
| `1` | At least one mismatch and no unverified case |
| `2` | An unverified case, incomplete run, or execution error; other cases may also have mismatches |

HTTP 200 without a decoded supported response is **not a match**. If the run
contains both mismatches and unverified cases, its overall status is
`unverified`; review the individual results too.

A first-party API 403 or 429 aborts the walkthrough without a completed report.
The observer hooks are restored during cleanup and the opened browser is
closed. Since the operator browses manually, the framework cannot prevent
requests the application makes before it observes the stop condition.

### Reporting a reproducible finding

Include the following in the team's approved defect tracker:

```text
Deployment/build and dataset:
Framework commit and case name:
Page, chart, and exact filter selections:
Endpoint:
Expected inputs and their verified UI/supporting consumers:
Observed entity/stock counts and additional or missing coordinates:
Case status and process exit code:
Steps to reproduce and fresh-request control used:
Sanitized report attachment:
```

Describe an unneeded field as **beyond the verified current-view inputs**.
Do not label it an authorization vulnerability without separate entitlement
evidence. Do not add tokens, cookies, credentials, or raw response bodies to
the defect.

## 6. Developers: investigate and verify a fix

1. Reproduce the same deployment, dataset, case, and UI selections.
2. Check the response against all current consumers: plotted data, tooltip,
   status, export, and calculations.
3. If an additional input is unnecessary, remove it from this response or
   return only the required derived measures while preserving UI behavior.
4. If it has a legitimate consumer, document that consumer and update the
   contract deliberately. Do not relax expectations merely to turn a mismatch
   into a match.
5. Run framework tests, then rerun the same UI case with fresh traffic and a
   new output directory. Review related chart interactions and exports too;
   this framework does not automatically verify them.

### Add or change a case

Use an approved local JSON list with `--api-cases`:

```powershell
.\.venv\Scripts\python.exe assessment.py --api-regression --api-cases .\my-api-cases.json --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\api-custom-001
```

Start from [api_cases.json](api_cases.json). A custom list can contain only the
case you want to retest; the command runs the entries in list order.

| Contract field | What to specify |
|---|---|
| `name`, `instructions` | A unique name and complete manual setup/fresh-request instructions |
| `route`, `path` | Documented application route and exact supported `/api/persona-series/...` endpoint |
| `chart_id` | The deployed ECharts element's DOM ID |
| `series_count`, `point_count` | Expected visible chart series and total data-point counts |
| `years` | Expected response year labels in order |
| `measures` | Required years for each supported measure, for example `{"hh":[2025],"fw":[2025,2035]}` |
| `entities` | Exact API entity identifiers; prefer this when known |
| `entity_count` | Alternative to `entities`; cardinality only |
| `forbidden_entities` | Optional explicit exclusions, such as `["CA"]` |
| `axis_terms` | Optional text that must appear in the combined chart axis names |
| `allowed_inputs` | Optional supporting inputs, each with a documented consumer reason |

Use **either** `entities` **or** `entity_count`. Exact-entity contracts compare
response identifiers with the declared set; the tester still verifies that
the UI selected those identities. Count-only contracts cannot catch equally
sized entity substitutions or prove numerical ranking accuracy.

For an exact-entity case, the following optional property permits a supporting
input without requiring the API to deliver it:

```json
{
  "allowed_inputs": [
    {
      "entity": "CA",
      "measure": "hh",
      "years": [2025],
      "reason": "Verified national household status calculation"
    }
  ]
}
```

This is a property example, **not a complete case file**, and is not enabled
by default. Verify the current consumer before adding it. Required inputs
belong in `measures`; optional ancillary inputs belong in `allowed_inputs`.

New response families require explicit adapters and consumer expectations.
Do not mark an unsupported response matched merely because it returned 200.
Implementation: [api_regression.py](api_regression.py) and
[api_observer.js](api_observer.js); entry point:
[assessment.py](assessment.py).

## 7. Other workflows

### Eight-area inventory

```powershell
.\.venv\Scripts\python.exe assessment.py --all-pages --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\inventory-001
```

Sign in, then visit each prompted route manually:

| Area | Route |
|---|---|
| Overview | `#/dashboard/overview` |
| Province and Territories | `#/dashboard/province` |
| CMA | `#/dashboard/cma` |
| FSA | `#/dashboard/fsa` |
| Generational | `#/dashboard/generation` |
| Gender | `#/dashboard/gender` |
| Summary Report | `#/report` |
| Chart Builder | `#/builder` |

Wait for loading to finish and press Enter at each prompt. This mode records
headings, control labels, table headers/row counts, visible chart counts, and
limited first-party API metadata. It saves neither chart/table values nor API
response bodies. It does not assert whether APIs return additional inputs.
Wrong routes and first-party API 403/429 responses stop the walkthrough
without a completed report. Anonymous probes are unavailable in this mode.

### FSA chart capture

```powershell
.\.venv\Scripts\python.exe assessment.py --url 'https://<approved-host>/' --authorized --synthetic-data --output .\outputs\fsa-001
```

In the opened browser, sign in and open the FSA opportunity matrix. Set
Age/Income/Wealth to All and the growth window to 2025-2035 projected, then
press Enter. This mode writes the assessment files plus `chart-data.csv` and
`chart-data.json`, containing **actual displayed chart values**.

Optional FSA-only probes require separately approved same-origin `/api/`
endpoints:

- `--anonymous-url 'https://<host>/api/<path>'`: one unauthenticated GET;
  its response body is not inspected.
- `--anonymous-graphql-url 'https://<host>/api/<path>'`: one fixed, read-only
  introspection POST that inspects a bounded JSON result for schema exposure.

Neither follows redirects. A GET 403/429 skips the POST. Statuses alone do not
prove authorization or throttling. Do not add these flags to the other modes.

## 8. Troubleshooting

| Symptom | Action |
|---|---|
| No fresh response observed | Change the relevant control away and back after the case prompt; wait for rendering and retry in a new run |
| Response pending, unsuccessful, or not decoded | Confirm the chart finished loading and review the HTTP status; investigate the fetch/decode path rather than accepting HTTP 200 |
| `unsupported_response_shape` | Check whether the schema changed or a stock array no longer aligns with `years`; update the adapter and tests deliberately |
| Chart does not match the declared view | Verify page, chart, filters, metric, year window, series count, and deployed chart ID |
| Could not install the observer / no data after navigation | Return to the approved application after sign-in; restart and avoid full reloads or new tabs mid-case |
| Wrong route | Use the requested application area, not another chart with similar controls |
| HTTP 403 or 429 | Stop and involve the application owner; do not bypass the restriction or increase request volume |
| Output directory already exists | Choose a new directory; failed writes can leave a partial directory |
| Chromium executable is unavailable | Run the Playwright Chromium install command from setup; `--browser-executable` can select an approved installed Chromium browser |

XHR, workers, response clones, cached-only states, and unsupported decryption
paths may remain unverified. Review the observer support before interpreting
missing observations as missing backend data.

## 9. Framework tests and coverage limits

Run the existing test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests use synthetic fixtures, including real headless Chromium fetch/WebCrypto
flows, historical surplus shapes, minimized inputs, missing/stale evidence,
report generation, exit codes, and cleanup. They do **not** authenticate to or
certify the live development application. Passing framework tests proves the
tested framework behavior, not that a deployed API fix has passed.

The seven bundled cases are sampled regressions. They do not cover every
selection or all 19 financial-data routes seen in the historical client
review, much less every backend route. The eight-area inventory has broader
page coverage but no response-body comparisons.

Not established by these workflows:

- Full backend/API inventory or every filter combination.
- Financial calculation accuracy or the numerical correctness of Top 5.
- Cross-role/tenant authorization or entitlement boundaries.
- Comprehensive invalid-input/error-path coverage.
- Rate limits, load capacity, or security certification.
- Complete export behavior or every hidden/supporting consumer.

## 10. Evidence handling and historical context

API regression persists structural coordinates and metadata, not raw financial
stock values, plaintext response bodies, keys, cookies, authorization headers,
or URL queries. FSA capture intentionally exports chart values. Other metadata,
including entity identifiers, may also be sensitive.

Generated run outputs are ignored by Git. Review and sanitize evidence, and
obtain approval before sharing. Do not commit credentials or raw captures.

The original all-pages command was a metadata inventory. Historical surplus
findings came from a separate authenticated browser-assisted review comparing
sampled API delivery with UI consumers; they were not assertions in that
original command. The API-regression mode makes the supported comparisons
repeatable, but a historical finding is not proof of the current deployment's
behavior. Rerun the relevant cases.

Detailed historical reports and scan evidence are outside this source handoff
and require separate sharing approval.
