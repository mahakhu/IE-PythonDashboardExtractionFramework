"""Run bounded API regression checks, an all-pages inventory, or FSA capture."""

import argparse
import csv
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


CHART_LABEL = "FSA opportunity bubble matrix"
MAX_POINTS = 5000
MAX_API_OBSERVATIONS = 200
MAX_GRAPHQL_BYTES = 1024 * 1024
INTROSPECTION_QUERY = "{ __schema { queryType { name } } }"
PAGE_ROUTES = (
    ("Overview", "/dashboard/overview"),
    ("Province and Territories", "/dashboard/province"),
    ("CMA", "/dashboard/cma"),
    ("FSA", "/dashboard/fsa"),
    ("Generational", "/dashboard/generation"),
    ("Gender", "/dashboard/gender"),
    ("Summary Report", "/report"),
    ("Chart Builder", "/builder"),
)
COLUMNS = [
    "average_financial_wealth_2025_cad",
    "financial_wealth_cagr_2025_2035_percent",
    "bubble_size_total_financial_wealth_2025_cad",
    "label",
    "category_code",
]

PAGE_INVENTORY_SCRIPT = """() => {
    const visible = element => {
        const style = window.getComputedStyle(element);
        return element.getClientRects().length > 0 &&
            style.visibility !== 'hidden' && style.display !== 'none';
    };
    const text = element => (element.innerText || element.textContent || '')
        .replace(/\\s+/g, ' ').trim().slice(0, 120);
    const controls = Array.from(document.querySelectorAll('input, select, textarea'))
        .filter(visible)
        .map(element => {
            const labels = Array.from(element.labels || []).map(text).filter(Boolean);
            return element.getAttribute('aria-label') || labels.join(' ') ||
                element.getAttribute('title') || '';
        })
        .filter(Boolean).slice(0, 40);
    const tables = Array.from(document.querySelectorAll('table'))
        .filter(visible).slice(0, 30)
        .map(table => ({
            headers: Array.from(table.querySelectorAll('thead th')).map(text).slice(0, 30),
            row_count: table.querySelectorAll('tbody tr').length
        }));
    return {
        headings: Array.from(document.querySelectorAll('h1, h2, h3'))
            .filter(visible).map(text).filter(Boolean).slice(0, 40),
        controls,
        tables,
        visible_chart_count: Array.from(document.querySelectorAll('canvas, [role="img"]'))
            .filter(visible).length
    };
}"""

CHART_SCRIPT = """({label, maxPoints}) => {
    if (!window.echarts || typeof window.echarts.getInstanceByDom !== 'function') {
        return null;
    }
    for (const node of document.querySelectorAll('div')) {
        const chart = window.echarts.getInstanceByDom(node);
        const container = node.closest('[role="img"]') || node.parentElement;
        if (!chart || !container || container.getAttribute('aria-label') !== label ||
            container.getClientRects().length === 0) continue;
        const option = chart.getOption();
        if ((option.series || []).some(s => !Array.isArray(s.data) || s.data.length > maxPoints)) {
            throw new Error('Chart series is missing or exceeds the capture limit');
        }
        return {
            series: (option.series || []).map(s => ({type: s.type, data: s.data})),
            x_axis: (option.xAxis || []).map(a => a.name || null),
            y_axis: (option.yAxis || []).map(a => a.name || null)
        };
    }
    return null;
}"""


def validate_page_route(page_url, target_origin, expected_route):
    parts = urlsplit(page_url)
    if origin(page_url.split("#", 1)[0]) != target_origin:
        raise ValueError("Page must remain on the exact approved target origin")
    actual_route = parts.fragment.split("?", 1)[0]
    if actual_route != expected_route:
        raise ValueError(f"Expected page route #{expected_route}, found #{parts.fragment}")


def first_party_api_observation(response, target_origin):
    parts = urlsplit(response.url)
    if parts.scheme != "https" or not parts.path.startswith("/api/"):
        return None
    if origin(response.url.split("#", 1)[0]) != target_origin:
        return None
    headers = response.headers
    return {
        "path": parts.path,
        "method": response.request.method,
        "status": response.status,
        "content_type": headers.get("content-type"),
        "cache_control": headers.get("cache-control"),
        "rate_header_present": any(
            name.lower().startswith(("ratelimit", "x-ratelimit", "retry-after"))
            for name in headers
        ),
    }


def origin(url):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.fragment
    ):
        raise ValueError("URLs must use HTTPS and cannot contain credentials or fragments")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("URL has an invalid port") from exc
    if port == 0:
        raise ValueError("URL has an invalid port")
    return parts.hostname.lower(), 443 if port is None else port


def validate_anonymous_url(target, anonymous_url):
    if origin(target) != origin(anonymous_url):
        raise ValueError("Anonymous probe must use the exact target origin")
    parts = urlsplit(anonymous_url)
    if not parts.path.startswith("/api/"):
        raise ValueError("Anonymous probe must be an explicitly selected /api/ path")
    sensitive_names = ("token", "secret", "password", "key", "auth", "code")
    for name, _ in parse_qsl(parts.query, keep_blank_values=True):
        if any(word in name.lower() for word in sensitive_names):
            raise ValueError("Anonymous probe URL must not contain credential-like parameters")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def anonymous_probe(url):
    opener = build_opener(NoRedirect())
    try:
        response = opener.open(Request(url, method="GET"), timeout=10)
    except HTTPError as exc:
        response = exc
    except URLError as exc:
        raise RuntimeError(f"Anonymous request failed: {exc.reason}") from exc
    with response:
        return {
            "path": urlsplit(url).path,
            "status": response.status,
            "content_type": response.headers.get("Content-Type"),
            "redirects_followed": False,
            "body_inspected": False,
        }


def graphql_probe(url):
    payload = json.dumps({"query": INTROSPECTION_QUERY}).encode("utf-8")
    request = Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        response = build_opener(NoRedirect()).open(request, timeout=10)
    except HTTPError as exc:
        response = exc
    except URLError as exc:
        raise RuntimeError(f"GraphQL request failed: {exc.reason}") from exc
    with response:
        result = {
            "path": urlsplit(url).path,
            "status": response.status,
            "content_type": response.headers.get("Content-Type"),
            "redirects_followed": False,
            "body_outcome": "not_json",
            "schema_exposed": None,
            "errors_present": None,
        }
        content_type = (result["content_type"] or "").split(";", 1)[0].strip().lower()
        if content_type not in ("application/json", "application/graphql-response+json"):
            return result
        body = response.read(MAX_GRAPHQL_BYTES + 1)
        if len(body) > MAX_GRAPHQL_BYTES:
            result["body_outcome"] = "too_large"
            return result
        try:
            parsed = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            result["body_outcome"] = "invalid_json"
            return result
        if not isinstance(parsed, dict):
            result["body_outcome"] = "unexpected_json"
            return result
        data = parsed.get("data")
        schema = data.get("__schema") if isinstance(data, dict) else None
        query_type = schema.get("queryType") if isinstance(schema, dict) else None
        name = query_type.get("name") if isinstance(query_type, dict) else None
        result["body_outcome"] = "json"
        result["schema_exposed"] = isinstance(name, str) and bool(name)
        result["errors_present"] = bool(parsed.get("errors"))
        return result


def validate_chart(chart):
    if not isinstance(chart, dict):
        raise ValueError("Expected an FSA chart object")
    series = chart.get("series")
    if not isinstance(series, list) or len(series) != 1:
        raise ValueError("Expected exactly one FSA matrix series")
    item = series[0]
    if not isinstance(item, dict) or item.get("type") != "scatter":
        raise ValueError("Expected an FSA scatter series")
    points = item.get("data")
    if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
        raise ValueError(f"Chart must contain between 1 and {MAX_POINTS} points")
    expected_x = "Average Financial Wealth (2025, CAD)"
    expected_y = "Financial Wealth CAGR 2025-2035 (%)"
    if chart.get("x_axis") != [expected_x] or chart.get("y_axis") != [expected_y]:
        raise ValueError("Unexpected chart axes; refusing to label the captured values")
    for point in points:
        if not isinstance(point, list) or len(point) != 5:
            raise ValueError("Unexpected chart point shape")
        for value in point[:3]:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("Chart point contains a non-numeric value")
            if not math.isfinite(value):
                raise ValueError("Chart point contains a non-finite value")
        if not all(isinstance(value, str) for value in point[3:]):
            raise ValueError("Chart point contains a non-text label or category")
    return points


def spreadsheet_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    if isinstance(value, str) and value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def make_summary(points, filters, network, anonymous, graphql=None, network_truncated=False):
    return {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "chart": CHART_LABEL,
        "filters": filters,
        "point_count": len(points),
        "distinct_labels": len({point[3] for point in points}),
        "observed_api_responses": network,
        "network_observations_truncated": network_truncated,
        "anonymous_probe": anonymous,
        "anonymous_graphql_introspection": graphql,
        "checklist": {
            "bulk_extraction": "observed_browser_chart_data",
            "slicing": "not_tested",
            "pagination": "not_tested",
            "graphql_introspection": (
                "schema_observed" if graphql and graphql.get("schema_exposed") is True
                else "not_tested" if not graphql or "skipped" in graphql
                else "inconclusive"
            ),
            "graphql_query_expansion": "not_tested",
            "crawler_throttling": "not_tested",
            "sensitive_field_classification": "not_evaluated",
            "tenant_and_role_isolation": "not_tested",
            "exports": "not_tested",
            "api_inventory_completeness": "not_evaluated",
            "storage_masking_and_error_policy": "not_evaluated",
            "security_architecture": "not_evaluated",
            "monitoring_alerting_and_ownership": "not_evaluated",
        },
        "limitations": [
            "Chart points are browser-visible data, not the complete model.",
            "No policy or authorization compliance is inferred from visible data or HTTP status.",
            "Browser credentials and raw network response bodies are not intentionally saved.",
            "Passive response observations cover only traffic seen during this run.",
        ],
    }


def write_all_pages_results(output, pages):
    output.mkdir(parents=True, exist_ok=False)
    api_responses = sum(len(page["api_responses"]) for page in pages)
    summary = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "manual_all_pages_ui_inventory",
        "page_count": len(pages),
        "pages": pages,
        "observed_api_response_count": api_responses,
        "network_observations_truncated": any(
            page["network_observations_truncated"] for page in pages
        ),
        "limitations": [
            "Pages were visited manually; this run did not crawl or navigate the application automatically.",
            "Chart and table values, API response bodies, cookies, authorization headers, and URL queries were not saved.",
            "This inventory does not establish backend completeness, authorization, tenant isolation, or security.",
        ],
    }
    with (output / "assessment.json").open("x", encoding="utf-8") as file:
        json.dump(summary, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")

    report = [
        "# Manual all-pages assessment",
        "",
        f"- Pages visited: {len(pages)}",
        f"- First-party API response observations: {api_responses}",
        f"- Network observations truncated: {summary['network_observations_truncated']}",
        "",
        "This is a manual UI inventory, not a security certification. The run did not crawl pages or save chart/table values or API response bodies.",
        "",
    ]
    for page in pages:
        inventory = page["inventory"]
        statuses = Counter(str(item["status"]) for item in page["api_responses"])
        report.extend([
            f"## {page['name']}",
            "",
            f"- Route: `#{page['route']}`",
            f"- Visible headings: {', '.join(inventory['headings']) or 'None observed'}",
            f"- Labeled controls: {', '.join(inventory['controls']) or 'None observed'}",
            f"- Tables: {len(inventory['tables'])}; visible chart regions: {inventory['visible_chart_count']}",
            f"- Table structures: {json.dumps(inventory['tables'], ensure_ascii=False)}",
            f"- Observed first-party API response statuses: {dict(statuses)}",
            f"- Network observations truncated for this page: {page['network_observations_truncated']}",
            "",
        ])
    (output / "assessment.md").write_text("\n".join(report), encoding="utf-8")
    return summary


def write_results(output, points, filters, network, anonymous, graphql=None, network_truncated=False):
    output.mkdir(parents=True, exist_ok=False)
    summary = make_summary(points, filters, network, anonymous, graphql, network_truncated)
    data = {"metadata": summary, "columns": COLUMNS, "points": points}
    with (output / "chart-data.json").open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")
    with (output / "chart-data.csv").open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        writer.writerows([spreadsheet_cell(value) for value in point] for point in points)
    with (output / "assessment.json").open("x", encoding="utf-8") as file:
        json.dump(summary, file, ensure_ascii=False, indent=2)
        file.write("\n")
    counts = Counter(str(item["status"]) for item in network)
    anonymous_text = "Not run" if anonymous is None else (
        f"HTTP {anonymous['status']} for {anonymous['path']}; response body not inspected"
    )
    graphql_text = "Not run" if graphql is None else json.dumps(graphql, ensure_ascii=False)
    report = (
        "# Data extraction assessment\n\n"
        f"- Chart: {CHART_LABEL}\n"
        f"- Captured points: {len(points)}; distinct labels: {summary['distinct_labels']}\n"
        f"- Filters: {json.dumps(filters, ensure_ascii=False)}\n"
        f"- Observed first-party API response statuses: {dict(counts)}\n"
        f"- Network observations truncated: {network_truncated}\n"
        f"- Optional unauthenticated GET: {anonymous_text}\n\n"
        f"- Optional anonymous GraphQL introspection: {graphql_text}\n\n"
        "Browser-visible data was extracted; this is not evidence of unauthorized access "
        "or full-model extraction. A status code alone does not establish authorization.\n\n"
        "Slicing, pagination, GraphQL query expansion, crawler throttling, "
        "field classification, tenant isolation, exports, complete API inventory, storage and "
        "masking policy, security architecture, monitoring, and ownership were not tested or "
        "evaluated. Confirm policy and collect separate evidence.\n"
    )
    (output / "assessment.md").write_text(report, encoding="utf-8")
    return summary


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Approved HTTPS app URL")
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--authorized", action="store_true", help="Confirm authorization")
    parser.add_argument("--synthetic-data", action="store_true", help="Confirm synthetic data")
    parser.add_argument(
        "--all-pages",
        action="store_true",
        help="Manually inventory all eight documented application pages without capturing data values",
    )
    parser.add_argument(
        "--api-regression", action="store_true",
        help="Compare fresh API response coordinates with manually selected UI case contracts",
    )
    parser.add_argument(
        "--api-cases", type=Path,
        default=Path(__file__).with_name("api_cases.json"),
        help="API regression case contracts (default: bundled api_cases.json)",
    )
    parser.add_argument("--browser-executable", help="Optional installed Chromium browser")
    parser.add_argument(
        "--anonymous-url",
        help="Optional exact same-origin /api/ URL for one unauthenticated GET",
    )
    parser.add_argument(
        "--anonymous-graphql-url",
        help="Optional exact same-origin /api/ GraphQL endpoint for one introspection POST",
    )
    args = parser.parse_args(argv)
    if not args.authorized or not args.synthetic_data:
        parser.error("--authorized and --synthetic-data are required")
    if args.all_pages and args.api_regression:
        parser.error("--all-pages and --api-regression are separate modes")
    if (args.all_pages or args.api_regression) and (args.anonymous_url or args.anonymous_graphql_url):
        parser.error("Anonymous probes are only available in FSA capture mode")
    try:
        origin(args.url)
        if args.anonymous_url:
            validate_anonymous_url(args.url, args.anonymous_url)
        if args.anonymous_graphql_url:
            validate_anonymous_url(args.url, args.anonymous_graphql_url)
    except ValueError as exc:
        parser.error(str(exc))
    if args.output.exists():
        parser.error("output directory must not already exist")
    return args


def run_all_pages(args, sync_playwright, playwright_error):
    pages: List[Dict[str, Any]] = []
    active_page: List[Optional[Dict[str, Any]]] = [None]
    observed_count = [0]
    stopped = []
    target_origin = origin(args.url)

    def observe(response):
        observation = first_party_api_observation(response, target_origin)
        if observation is None:
            return
        if observation["status"] in (403, 429):
            stopped.append(observation["status"])
        current = active_page[0]
        if current is None:
            return
        if observed_count[0] < MAX_API_OBSERVATIONS:
            current["api_responses"].append(observation)
            observed_count[0] += 1
        else:
            current["network_observations_truncated"] = True

    try:
        with sync_playwright() as playwright:
            if args.browser_executable:
                browser = playwright.chromium.launch(
                    headless=False, executable_path=args.browser_executable
                )
            else:
                browser = playwright.chromium.launch(headless=False)
            try:
                context = browser.new_context(accept_downloads=False, service_workers="block")
                page = context.new_page()
                page.on("response", observe)
                page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
                input("Sign in with the approved test account, then press Enter to begin: ")
                for name, route in PAGE_ROUTES:
                    current = {
                        "name": name,
                        "route": route,
                        "api_responses": [],
                        "network_observations_truncated": False,
                        "inventory": {},
                    }
                    active_page[0] = current
                    input(
                        f"Navigate manually to #{route}, wait for it to finish loading, "
                        "then press Enter: "
                    )
                    page.wait_for_timeout(500)
                    if stopped:
                        raise RuntimeError(
                            f"Stopped after HTTP {stopped[0]} from a first-party API"
                        )
                    validate_page_route(page.url, target_origin, route)
                    inventory = page.evaluate(PAGE_INVENTORY_SCRIPT)
                    if not isinstance(inventory, dict):
                        raise RuntimeError(f"Could not inventory {name}")
                    current["inventory"] = inventory
                    pages.append(current)
            finally:
                browser.close()
        if stopped:
            raise RuntimeError(f"Stopped after HTTP {stopped[0]} from a first-party API")
        summary = write_all_pages_results(args.output, pages)
    except (ValueError, RuntimeError, OSError, EOFError, playwright_error) as exc:
        print(f"Assessment incomplete: {exc}", file=sys.stderr)
        return 2
    print(f"Inventoried {summary['page_count']} pages in {args.output}")
    print("Page structure and response metadata only; no chart, table, or API body data was saved.")
    return 0


def main(argv=None):
    args = parse_arguments(argv)
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is missing. Install the dependencies in requirements.txt.", file=sys.stderr)
        return 2

    if args.all_pages:
        return run_all_pages(args, sync_playwright, PlaywrightError)
    if args.api_regression:
        from api_regression import run_api_regression

        return run_api_regression(args, sync_playwright, PlaywrightError)

    responses = []
    stopped = []
    network_truncated = [False]
    target_origin = origin(args.url)
    try:
        with sync_playwright() as playwright:
            if args.browser_executable:
                browser = playwright.chromium.launch(
                    headless=False, executable_path=args.browser_executable
                )
            else:
                browser = playwright.chromium.launch(headless=False)
            try:
                context = browser.new_context(accept_downloads=False, service_workers="block")
                page = context.new_page()

                def observe(response):
                    observation = first_party_api_observation(response, target_origin)
                    if observation is None:
                        return
                    if observation["status"] in (403, 429):
                        stopped.append(observation["status"])
                    if len(responses) < MAX_API_OBSERVATIONS:
                        responses.append(observation)
                    else:
                        network_truncated[0] = True

                page.on("response", observe)
                page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
                print("Sign in and navigate to the FSA opportunity matrix in the opened browser.")
                input("When the chart is loaded, press Enter here: ")
                page.wait_for_timeout(500)
                if stopped:
                    raise RuntimeError(f"Stopped after HTTP {stopped[0]} from a first-party API")
                found = []
                for frame in page.frames:
                    if not frame.url.startswith("https://"):
                        continue
                    if origin(frame.url.split("#", 1)[0]) != target_origin:
                        continue
                    chart = frame.evaluate(
                        CHART_SCRIPT, {"label": CHART_LABEL, "maxPoints": MAX_POINTS}
                    )
                    if chart is not None:
                        found.append((frame, chart))
                if len(found) != 1:
                    raise RuntimeError(f"Expected one visible FSA chart; found {len(found)}")
                frame, chart = found[0]
                points = validate_chart(chart)
                filters = {}
                for name in ("Age", "Income", "Wealth"):
                    selected = frame.get_by_role("combobox", name=name, exact=True).locator("option:checked")
                    if selected.count() != 1:
                        raise RuntimeError(f"Could not identify the selected {name} filter")
                    filters[name] = selected.inner_text()
                if filters != {"Age": "All", "Income": "All", "Wealth": "All"}:
                    raise RuntimeError("The FSA capture currently requires Age, Income and Wealth set to All")
                window = frame.get_by_role("combobox", name="Growth window", exact=True).locator("option:checked")
                if window.count() != 1 or "2025" not in window.inner_text() or "2035" not in window.inner_text():
                    raise RuntimeError("The FSA capture requires the 2025-2035 projected growth window")
                filters["Growth window"] = window.inner_text()
            finally:
                browser.close()
        if stopped:
            raise RuntimeError(f"Stopped after HTTP {stopped[0]} from a first-party API")
        anonymous = anonymous_probe(args.anonymous_url) if args.anonymous_url else None
        graphql = None
        if args.anonymous_graphql_url:
            if anonymous and anonymous["status"] in (403, 429):
                graphql = {"skipped": "Earlier probe returned 403 or 429"}
            else:
                graphql = graphql_probe(args.anonymous_graphql_url)
        summary = write_results(
            args.output, points, filters, responses, anonymous, graphql, network_truncated[0]
        )
    except (ValueError, RuntimeError, OSError, EOFError, PlaywrightError) as exc:
        print(f"Assessment incomplete: {exc}", file=sys.stderr)
        return 2
    print(f"Captured {summary['point_count']} points in {args.output}")
    print("Other checklist checks remain incomplete; see assessment.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
